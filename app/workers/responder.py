"""Envio de uma resposta ao hóspede: gateway → mensagem de saída → audit_log (regra 8)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.telegram import TelegramGateway, outbound_id
from app.adapters.whatsapp import GatewayError, Media, WhatsAppGateway
from app.core import app_events
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.masking import mask_pii
from app.core.rls import tenant_session
from app.domain.callback import returns_here, without_return_here
from app.domain.simulation import SIMULATED_STATUS, is_simulated_phone, simulated_external_id
from app.models import Contact, Conversation, ConversationMedia, Message, TenantChannel
from app.models.enums import Direction, MessageKind, MessageOrigin
from app.workers.channel import ChannelMissingError, channel_for
from app.workers.channels import (
    TELEGRAM,
    WEB,
    TelegramTarget,
    contact_channel_enabled,
    telegram_target,
)

log = get_logger(__name__)


class RecipientUnavailableError(Exception):
    """Contato sem telefone (anonimizado) ou com opt-out."""


@dataclass(frozen=True)
class Author:
    """Quem da equipe escreveu (app móvel, D098). Sem autor, a mensagem é do assistente."""

    user_id: uuid.UUID
    client_id: uuid.UUID | None = None
    origin: str = MessageOrigin.PANEL.value


@dataclass(frozen=True)
class Delivery:
    external_id: str
    status: str | None = None
    error: str | None = None
    simulated: bool = False
    channel_id: uuid.UUID | None = None
    """Canal da imobiliária (Telegram ou site) cujo `last_outbound_at` avança."""
    channel: str | None = None


@dataclass(frozen=True)
class OutboundImage:
    """D101: imagem já sem metadados e já gravada no `MediaStorage`, pronta para sair."""

    media_id: uuid.UUID
    storage_key: str
    mime_type: str
    sha256: str
    expires_at: datetime
    content: bytes = field(repr=False)

    @property
    def size_bytes(self) -> int:
        return len(self.content)

    def audit(self) -> dict[str, Any]:
        """O que vai para a trilha: ids, tipo, tamanho e hash; nunca o conteúdo."""
        return {"media_id": str(self.media_id), "mime_type": self.mime_type,
                "size_bytes": self.size_bytes, "sha256": self.sha256}  # fmt: skip


async def send_reply(
    sessions: async_sessionmaker[AsyncSession],
    gateway: WhatsAppGateway,
    keyring: Keyring,
    *,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    text: str,
    event_type: str,
    audit_payload: dict[str, Any],
    snapshot_hash: str | None,
    now: datetime,
    audit_text: str | None = None,
    telegram: TelegramGateway | None = None,
) -> str:
    external_id, _ = await deliver_reply(
        sessions, gateway, keyring, tenant_id=tenant_id, conversation_id=conversation_id,
        text=text, event_type=event_type, audit_payload=audit_payload,
        snapshot_hash=snapshot_hash, now=now, audit_text=audit_text, telegram=telegram,
    )  # fmt: skip
    return external_id


async def deliver_reply(
    sessions: async_sessionmaker[AsyncSession],
    gateway: WhatsAppGateway,
    keyring: Keyring,
    *,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    text: str,
    event_type: str,
    audit_payload: dict[str, Any],
    snapshot_hash: str | None,
    now: datetime,
    audit_text: str | None = None,
    telegram: TelegramGateway | None = None,
    author: Author | None = None,
    image: OutboundImage | None = None,
) -> tuple[str, uuid.UUID]:
    """Envia `text` pelo canal do hóspede, grava a mensagem de saída e o evento de auditoria.
    Devolve o id externo.

    `audit_text` substitui o texto no `audit_log` (imutável) quando a mensagem leva dado
    pessoal que precisa poder ser apagado a pedido do titular (ex.: telefone do hóspede).

    Telefone do simulador do operador (`+55 00 99999-0xxx`): nada vai ao gateway nem à Meta,
    nem é preciso número conectado; a mensagem é gravada com status `simulated`.
    Telegram (D061): sai pela Bot API do bot da imobiliária; erro definitivo (ex.: o cliente
    bloqueou o bot) fica gravado como `failed`, erro passageiro sobe para a fila repetir.
    Chat do site (D082): não há gateway; a mensagem gravada aqui é o que o navegador do
    visitante busca (`GET /api/webchat/.../mensagens`).

    Devolve o id externo e o id da mensagem gravada. Com `author` (app móvel, D098), a
    mensagem fica com a origem, a pessoa e o `client_id` do envio. Com `image` (D101), sai a
    imagem e `text` é a legenda (pode ser vazia).
    """
    async with tenant_session(sessions, tenant_id) as session:
        contact = await session.scalar(
            select(Contact)
            .join(Conversation, Conversation.contact_id == Contact.id)
            .where(Conversation.id == conversation_id)
        )
        if contact is None or contact.opted_out_at is not None:
            raise RecipientUnavailableError("contato indisponível para mensagens")
        if not returns_here(contact.channel):
            # D083: sem retorno pela conversa, nenhum texto promete o corretor "por aqui".
            text = without_return_here(text)
        target, web_channel = None, None
        if contact.channel == WEB:
            if not await contact_channel_enabled(session, contact):
                raise ChannelMissingError("chat do site desligado")
            web_channel = contact.channel_id
        elif contact.channel == TELEGRAM:
            target = await telegram_target(session, keyring, tenant_id, contact)
            if target is None:
                raise ChannelMissingError("canal Telegram desligado ou sem token")
        elif contact.phone_e164 is None:
            raise RecipientUnavailableError("contato indisponível para mensagens")
        phone = contact.phone_e164
        simulated = target is None and web_channel is None and is_simulated_phone(phone)
        skip_whatsapp = simulated or target is not None or web_channel is not None
        channel = None if skip_whatsapp else await channel_for(session, tenant_id, keyring)
    if web_channel is not None:
        delivery = Delivery(f"web-out:{uuid.uuid4()}", "sent", channel_id=web_channel, channel=WEB)
    elif target is not None:
        delivery = await _send_telegram(telegram, target, text, image)
    elif channel is None:
        delivery = Delivery(simulated_external_id(), SIMULATED_STATUS, simulated=True)
    else:
        to = (phone or "").removeprefix("+")
        external = (
            await gateway.send_image(channel, to, Media(image.content, image.mime_type), text)
            if image is not None
            else await gateway.send_text(channel, to, text)
        )
        delivery = Delivery(external)
    message_id = await record_outbound(
        sessions, tenant_id, conversation_id, text, delivery, now=now, event_type=event_type,
        audit_payload=audit_payload, snapshot_hash=snapshot_hash, audit_text=audit_text,
        author=author, image=image,
        kind=MessageKind.IMAGE.value if image is not None else MessageKind.TEXT.value,
    )  # fmt: skip
    if delivery.status == "failed":
        log.warning("entrega_falhou", channel=delivery.channel, motivo=delivery.error)
    log.info(
        "resposta_simulada" if delivery.simulated else "resposta_enviada",
        event_type=event_type, conversation_id=str(conversation_id),
    )  # fmt: skip
    return delivery.external_id, message_id


async def _send_telegram(
    telegram: TelegramGateway | None, target: TelegramTarget, text: str,
    image: OutboundImage | None = None,
) -> Delivery:  # fmt: skip
    if telegram is None:
        raise ChannelMissingError("gateway do Telegram não configurado neste processo")
    try:
        if image is not None:
            message_id = await telegram.send_photo(
                target.token, target.chat_id, image.content, image.mime_type, text or None
            )
        else:
            message_id = await telegram.send_message(target.token, target.chat_id, text)
    except GatewayError as exc:
        if exc.retryable:
            raise
        failed_id = f"telegram-failed:{uuid.uuid4()}"
        return Delivery(
            failed_id, "failed", mask_pii(str(exc))[:200], False, target.channel_id, TELEGRAM
        )
    external = outbound_id(target.channel_id, target.chat_id, message_id)
    return Delivery(external, "sent", channel_id=target.channel_id, channel=TELEGRAM)


async def record_outbound(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    text: str,
    delivery: Delivery,
    *,
    now: datetime,
    event_type: str,
    audit_payload: dict[str, Any],
    snapshot_hash: str | None,
    audit_text: str | None,
    author: Author | None = None,
    kind: str = MessageKind.TEXT.value,
    image: OutboundImage | None = None,
) -> uuid.UUID:
    """Grava a mensagem de saída, avança a conversa, audita e avisa o app (D098). Com `image`
    (D101), grava também a `conversation_media` ligada à mensagem, na mesma transação."""
    async with tenant_session(sessions, tenant_id) as session:
        message = Message(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            direction=Direction.OUTBOUND,
            kind=kind,
            external_id=delivery.external_id,
            body=text,
            origin=author.origin if author else MessageOrigin.ASSISTANT,
            sent_by_user_id=author.user_id if author else None,
            client_id=author.client_id if author else None,
            delivery_status=delivery.status,
            delivery_status_at=now if delivery.status else None,
            delivery_error=delivery.error,
        )
        session.add(message)
        await session.flush()
        if image is not None:
            session.add(ConversationMedia(
                id=image.media_id, tenant_id=tenant_id, conversation_id=conversation_id,
                message_id=message.id, storage_key=image.storage_key, mime_type=image.mime_type,
                size_bytes=image.size_bytes, sha256=image.sha256, expires_at=image.expires_at,
            ))  # fmt: skip
            extra_media: dict[str, Any] = image.audit()
        else:
            extra_media = {}
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                last_message_at=now,
                first_response_at=func.coalesce(Conversation.first_response_at, now),
            )
        )
        if delivery.channel_id is not None and delivery.status == "sent":
            await session.execute(
                update(TenantChannel)
                .where(TenantChannel.id == delivery.channel_id)
                .values(last_outbound_at=now)
            )
        extra: dict[str, Any] = {"simulated": True} if delivery.simulated else {}
        if delivery.channel is not None:
            extra = {"channel": delivery.channel, "delivery_status": delivery.status}
        await append_audit(
            session,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            event_type=event_type,
            snapshot_hash=snapshot_hash,
            payload={
                **audit_payload,
                "text": text if audit_text is None else audit_text,
                "external_id": delivery.external_id,
                **extra,
                **extra_media,
            },
        )
        app_events.emit(session, app_events.AppEvent(
            tenant_id, app_events.MESSAGE_NEW,
            {"conversation_id": str(conversation_id), "message_id": str(message.id),
             "from": "agent" if author else "assistant"},
            audience=app_events.CONVERSATION, ref=str(conversation_id),
        ))  # fmt: skip
        return message.id
