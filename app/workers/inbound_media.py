"""Imagem recebida do cliente (D102): baixada pelo worker, limpa e guardada como a enviada.

O webhook só grava a referência do canal (`media_ref`: id da Meta ou `file_id` do Telegram).
Aqui, fora de transação e já com o lote reservado, o worker baixa os bytes pela API oficial,
passa pelo mesmo `domain.media.sanitize` da imagem enviada (magic bytes, 5 MB, 40 MP, só os
pixels: EXIF/GPS saem) e grava no `MediaStorage` com o mesmo prazo de retenção. Na mesma
transação: a linha em `conversation_media` (FORCE RLS), `media_ref` apagado (a referência do
canal não fica no banco) e `audit_log` só com id, hash e tamanho.

Recusada ou falha no download: nada vai para o disco, `media_ref` é apagado do mesmo jeito e a
conversa mostra "imagem não recebida". Imobiliária suspensa ou cancelada: nem baixa.
Vídeo, documento, figurinha e localização nunca são baixados (minimização, LGPD).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Final

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.media_storage import MediaStorage, MediaStorageError, storage_key
from app.adapters.telegram import TelegramGateway
from app.adapters.whatsapp import GatewayError, WhatsAppGateway
from app.core import app_events
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import media
from app.models import Contact, Conversation, ConversationMedia, Message
from app.models.enums import MessageKind
from app.workers.channel import ChannelMissingError, channel_for
from app.workers.channels import telegram_target

log = get_logger(__name__)

TELEGRAM: Final = "telegram"
DEFAULT_RETENTION_DAYS: Final = 90


class _NotReceivedError(Exception):
    """Motivo curto e fixo (vai para o `audit_log`), nunca dado do cliente."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class InboundMediaReceiver:
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        gateway: WhatsAppGateway,
        keyring: Keyring,
        storage: MediaStorage,
        clock: Callable[[], datetime],
        telegram: TelegramGateway | None = None,
        retention_days: int = DEFAULT_RETENTION_DAYS,
    ) -> None:
        self.sessions, self.gateway, self.keyring = sessions, gateway, keyring
        self.storage, self.telegram, self.clock = storage, telegram, clock
        self.retention_days = retention_days

    async def receive(
        self, tenant_id: uuid.UUID, messages: Sequence[Message], *, download: bool = True
    ) -> int:
        """Trata as imagens do lote reservado; devolve quantas ficaram guardadas."""
        stored = 0
        for message in messages:
            if message.kind != MessageKind.IMAGE or not message.media_ref:
                continue
            if not download:
                await self._give_up(tenant_id, message, "tenant_inactive")
            elif await self._receive_one(tenant_id, message):
                stored += 1
            message.media_ref = None
        return stored

    async def _receive_one(self, tenant_id: uuid.UUID, message: Message) -> bool:
        try:
            content = await self._download(tenant_id, message)
            clean = await asyncio.to_thread(media.sanitize, content)
        except media.MediaRejectedError as exc:
            await self._give_up(tenant_id, message, exc.code.lower())
            return False
        except _NotReceivedError as exc:
            await self._give_up(tenant_id, message, exc.code)
            return False
        media_id = uuid.uuid4()
        key = storage_key(tenant_id, media_id, clean.extension)
        try:
            await self.storage.save(tenant_id, key, clean.content)
        except (MediaStorageError, OSError) as exc:
            log.warning("imagem_recebida_sem_disco", error_type=type(exc).__name__)
            await self._give_up(tenant_id, message, "storage_failed")
            return False
        try:
            saved = await self._record(tenant_id, message, media_id, key, clean)
        except BaseException:
            await self.storage.delete(tenant_id, key)
            raise
        if not saved:  # outro worker já guardou esta mensagem (reentrega)
            await self.storage.delete(tenant_id, key)
        return saved

    async def _download(self, tenant_id: uuid.UUID, message: Message) -> bytes:
        ref = message.media_ref or ""
        try:
            async with tenant_session(self.sessions, tenant_id) as session:
                contact = await session.scalar(
                    select(Contact)
                    .join(Conversation, Conversation.contact_id == Contact.id)
                    .where(Conversation.id == message.conversation_id)
                )
                if contact is not None and contact.channel == TELEGRAM:
                    target = await telegram_target(session, self.keyring, tenant_id, contact)
                    channel = None
                else:
                    target, channel = None, await channel_for(session, tenant_id, self.keyring)
            if channel is not None:
                return (await self.gateway.fetch_media(channel, ref)).content
            if target is None or self.telegram is None:
                raise _NotReceivedError("channel_missing")
            return await self.telegram.download_file(target.token, ref)
        except ChannelMissingError:
            raise _NotReceivedError("channel_missing") from None
        except GatewayError as exc:
            log.warning("imagem_recebida_falhou", error_type=type(exc).__name__, status=exc.status)
            raise _NotReceivedError("download_failed") from None

    async def _record(
        self, tenant_id: uuid.UUID, message: Message, media_id: uuid.UUID, key: str,
        clean: media.CleanImage,
    ) -> bool:  # fmt: skip
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            taken = await session.scalar(
                select(exists().where(ConversationMedia.message_id == message.id))
            )
            if taken:
                return False
            session.add(ConversationMedia(
                id=media_id, tenant_id=tenant_id, conversation_id=message.conversation_id,
                message_id=message.id, storage_key=key, mime_type=clean.mime_type,
                size_bytes=len(clean.content), sha256=clean.sha256,
                expires_at=media.expires_at(now, self.retention_days),
            ))  # fmt: skip
            await self._forget_ref(session, message)
            await append_audit(
                session, tenant_id=tenant_id, conversation_id=message.conversation_id,
                event_type="inbound_image_received",
                payload={
                    "message_id": str(message.id), "media_id": str(media_id),
                    "sha256": clean.sha256, "size_bytes": len(clean.content),
                    "mime_type": clean.mime_type, "at": now.isoformat(),
                },
            )  # fmt: skip
            _notify(session, tenant_id, message)
        log.info("imagem_recebida_guardada", bytes=len(clean.content))
        return True

    async def _give_up(self, tenant_id: uuid.UUID, message: Message, reason: str) -> None:
        async with tenant_session(self.sessions, tenant_id) as session:
            await self._forget_ref(session, message)
            await append_audit(
                session, tenant_id=tenant_id, conversation_id=message.conversation_id,
                event_type="inbound_image_not_received",
                payload={"message_id": str(message.id), "reason": reason,
                         "at": self.clock().isoformat()},
            )  # fmt: skip
            _notify(session, tenant_id, message)
        log.info("imagem_recebida_descartada", reason=reason)

    @staticmethod
    async def _forget_ref(session: AsyncSession, message: Message) -> None:
        await session.execute(
            update(Message).where(Message.id == message.id).values(media_ref=None)
        )


def _notify(session: AsyncSession, tenant_id: uuid.UUID, message: Message) -> None:
    """O app recarrega a conversa (só ids, depois do commit, D098)."""
    app_events.emit(session, app_events.AppEvent(
        tenant_id, app_events.MESSAGE_NEW,
        {"conversation_id": str(message.conversation_id), "message_id": str(message.id),
         "from": "lead"},
        audience=app_events.CONVERSATION, ref=str(message.conversation_id),
    ))  # fmt: skip
