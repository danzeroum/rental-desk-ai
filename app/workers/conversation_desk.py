"""Mesa de conversa da equipe (D098, D100): um só serviço para o app móvel e para o painel.

Assumir, reatribuir, desfecho, ler a conversa, responder (texto, modelo aprovado ou ficha do
imóvel) e devolver ao assistente. As duas portas, `/api/v1/app/*` (Bearer) e `/painel/*` (cookie
e CSRF), só traduzem a entrada e a recusa (`DeskError`, com o código do contrato do app). Nenhuma
regra mora nelas: as regras puras estão em `app/domain/app_rules.py`.

- Assumir: atômico (linha travada); o assistente silencia pelo tempo da imobiliária (D087).
- Responder: só com a passagem assumida (gestor ou quem assumiu), imobiliária atendendo, cliente
  sem PARAR e, no WhatsApp, dentro das 24 h (fora disso, só modelo aprovado).
- `client_id` torna o envio idempotente por imobiliária: repetir devolve a mesma mensagem.
- Ficha do imóvel: montada pelo template Jinja do servidor (`render_brief`), com o aviso de
  confirmação do corretor; nada de valor ou código passa por outro caminho.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.media_storage import MediaStorage, MediaStorageError, storage_key
from app.adapters.telegram import TelegramGateway
from app.adapters.whatsapp import GatewayError, WhatsAppGateway
from app.core.crypto import Keyring
from app.core.masking import mask_pii
from app.core.rls import tenant_session
from app.domain import guest_templates, media
from app.domain.app_catalog import CatalogFilter, matches
from app.domain.app_rules import (
    Denied,
    Window,
    can_see_conversation,
    can_see_handoff,
    freeform_denied,
    refusal,
    reply_denied,
    text_problem,
    whatsapp_window,
)
from app.domain.modality import Modality
from app.domain.render import render_brief
from app.domain.simulation import SIMULATED_STATUS, is_simulated_phone, simulated_external_id
from app.models import (
    Contact,
    Conversation,
    ConversationMedia,
    Handoff,
    Message,
    Property,
    Tenant,
)
from app.models.enums import Direction, HandoffOutcome, HandoffStatus, MessageKind, MessageOrigin
from app.workers import takeover
from app.workers.channel import ChannelMissingError, channel_for
from app.workers.handoff_views import HandoffRow, handoff_query, load_rows, user_names
from app.workers.handoffs import HandoffPermissionError, HandoffService, HandoffStateError
from app.workers.responder import (
    Author,
    Delivery,
    OutboundImage,
    RecipientUnavailableError,
    deliver_reply,
    record_outbound,
)

PAGE: Final = 50
SEND_LOCK_SECONDS: Final = 60
PROPERTY_RESULTS: Final = 8
DEFAULT_TAKEOVER_MINUTES: Final = 1440
NOT_FOUND_HANDOFF: Final = "Passagem não encontrada nesta imobiliária."
NOT_FOUND_CONVERSATION: Final = "Conversa não encontrada nesta imobiliária."
MSG_NOT_YOURS_HANDOFF: Final = "Esta passagem está com outra pessoa da equipe."
MSG_NOT_YOURS_CONVERSATION: Final = "Só quem assumiu a passagem ou o gestor vê esta conversa."
MSG_NUMBER_OFF: Final = "O número de WhatsApp da imobiliária está desconectado."
MSG_CHANNEL_OFF: Final = "O canal desta conversa está desconectado."
MSG_RECIPIENT_GONE: Final = "Este contato não recebe mais mensagens."
MSG_OUTCOME_NOT_YOURS: Final = "Só quem assumiu a passagem ou o gestor marca o desfecho."
MSG_MANAGER_ONLY: Final = "Só o gestor reatribui uma passagem."
NOT_FOUND_MEDIA: Final = "Imagem não encontrada nesta imobiliária."
DEFAULT_MEDIA_RETENTION_DAYS: Final = 90


class DeskError(Exception):
    """Recusa com o código do contrato, o HTTP e a mensagem pronta para a tela."""

    def __init__(self, denied: Denied) -> None:
        super().__init__(denied.message)
        self.denied = denied


def _refuse(code: str, message: str) -> DeskError:
    return DeskError(refusal(code, message))


@dataclass(frozen=True)
class Actor:
    """Quem age: a imobiliária (lida na hora), a pessoa, o papel e a porta (`app`/`panel`)."""

    tenant: Tenant
    user_id: uuid.UUID
    is_manager: bool
    via: str

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.tenant.id


@dataclass(frozen=True)
class ConversationView:
    """Conversa + contato + passagem mais recente, lidos de uma vez."""

    conversation: Conversation
    contact: Contact
    handoff: HandoffRow | None
    mine: bool
    """A pessoa assumiu alguma passagem desta conversa."""
    last_inbound: datetime | None

    @property
    def handoff_status(self) -> str | None:
        return self.handoff.handoff.status if self.handoff else None

    def latest_is(self, user_id: uuid.UUID) -> bool:
        return self.handoff is not None and self.handoff.handoff.assumed_by == user_id

    def window(self, now: datetime) -> Window:
        return whatsapp_window(self.contact.channel, self.last_inbound, now)


@dataclass(frozen=True)
class MessagePage:
    items: list[Message]
    names: dict[uuid.UUID, str]
    has_more: bool
    media: dict[uuid.UUID, ConversationMedia] = field(default_factory=dict)
    """D101: imagem de cada mensagem (pelo id da mensagem)."""


@dataclass(frozen=True)
class MediaFile:
    """Imagem pronta para o endpoint autenticado; `content` vazio quando expurgada."""

    record: ConversationMedia
    content: bytes = field(repr=False)


def sender_type(message: Message) -> str:
    """`lead` (cliente), `assistant` (IA) ou `agent` (pessoa da equipe, inclusive pelo app do
    WhatsApp Business; ver `via_business_app`)."""
    if message.direction == Direction.INBOUND:
        return "lead"
    if message.origin == MessageOrigin.ASSISTANT:
        return "assistant"
    return "agent"


class Desk:
    """Os atos da equipe sobre passagens e conversas, com a mesma regra nas duas portas."""

    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], gateway: WhatsAppGateway,
        keyring: Keyring, telegram: TelegramGateway | None, redis: Redis,
        handoffs: HandoffService, actor: Actor, now: datetime,
        storage: MediaStorage | None = None,
        media_retention_days: int = DEFAULT_MEDIA_RETENTION_DAYS,
    ) -> None:  # fmt: skip
        self.sessions, self.gateway, self.keyring = sessions, gateway, keyring
        self.telegram, self.redis, self.handoffs = telegram, redis, handoffs
        self.actor, self.now = actor, now
        self.storage, self.media_retention_days = storage, media_retention_days

    @classmethod
    def from_state(cls, state: Any, actor: Actor, now: datetime) -> Desk:
        """Monta com o que o processo web guarda em `app.state`."""
        return cls(
            sessions=state.sessions, gateway=state.gateway, keyring=state.keyring,
            telegram=getattr(state, "telegram", None), redis=state.redis,
            handoffs=state.handoffs, actor=actor, now=now,
            storage=getattr(state, "media", None),
            media_retention_days=state.settings.media_retention_days,
        )  # fmt: skip

    @property
    def mute_for(self) -> timedelta:
        return timedelta(
            minutes=self.actor.tenant.human_takeover_minutes or DEFAULT_TAKEOVER_MINUTES
        )

    @asynccontextmanager
    async def db(self) -> AsyncIterator[AsyncSession]:
        async with tenant_session(
            self.sessions, self.actor.tenant_id, user_id=self.actor.user_id
        ) as session:
            yield session

    # --- Passagens ----------------------------------------------------------------------------

    async def handoff_row(self, handoff_id: uuid.UUID, *, check_access: bool = True) -> HandoffRow:
        async with self.db() as session:
            rows = await load_rows(session, handoff_query().where(Handoff.id == handoff_id))
        if not rows:
            raise _refuse("NOT_FOUND", NOT_FOUND_HANDOFF)
        h = rows[0].handoff
        if check_access and not can_see_handoff(
            is_manager=self.actor.is_manager, status=h.status,
            assumed_by_me=h.assumed_by == self.actor.user_id,
        ):  # fmt: skip
            raise _refuse("FORBIDDEN", MSG_NOT_YOURS_HANDOFF)
        return rows[0]

    def _already_assumed(self, row: HandoffRow) -> DeskError:
        """Quem perdeu a corrida (corretor ou gestor) fica sabendo quem assumiu."""
        if row.handoff.status == HandoffStatus.CLOSED:
            return _refuse("HANDOFF_ALREADY_ASSUMED", "Esta passagem já foi encerrada.")
        who = "Você" if row.handoff.assumed_by == self.actor.user_id else row.assumed_name
        return _refuse(
            "HANDOFF_ALREADY_ASSUMED",
            f"{who or 'Outra pessoa da equipe'} assumiu esta passagem antes.",
        )

    async def assume(self, handoff_id: uuid.UUID) -> HandoffRow:
        row = await self.handoff_row(handoff_id, check_access=False)
        if row.handoff.status != HandoffStatus.OPEN:
            raise self._already_assumed(row)
        try:
            await self.handoffs.assume(
                self.actor.tenant_id, handoff_id, self.actor.user_id, via="panel",
                mute_for=self.mute_for,
            )  # fmt: skip
        except HandoffStateError as exc:
            row = await self.handoff_row(handoff_id, check_access=False)
            raise self._already_assumed(row) from exc
        return await self.handoff_row(handoff_id)

    async def reassign(self, handoff_id: uuid.UUID, to_user: uuid.UUID) -> HandoffRow:
        if not self.actor.is_manager:
            raise _refuse("FORBIDDEN", MSG_MANAGER_ONLY)
        await self.handoff_row(handoff_id)
        try:
            await self.handoffs.reassign(
                self.actor.tenant_id, handoff_id, to_user, by=self.actor.user_id,
                mute_for=self.mute_for, via=self.actor.via,
            )  # fmt: skip
        except HandoffPermissionError as exc:
            raise _refuse("VALIDATION_ERROR", "Escolha uma pessoa da equipe.") from exc
        except HandoffStateError as exc:
            raise _refuse("CONFLICT", "Esta passagem já foi encerrada.") from exc
        return await self.handoff_row(handoff_id)

    async def outcome(
        self, handoff_id: uuid.UUID, outcome: HandoffOutcome, notes: str | None = None
    ) -> HandoffRow:
        h = (await self.handoff_row(handoff_id)).handoff
        if h.status == HandoffStatus.OPEN:
            raise _refuse("HANDOFF_NOT_ASSUMED", "Assuma a passagem antes de marcar o desfecho.")
        if h.status == HandoffStatus.CLOSED and h.outcome in {
            HandoffOutcome.WON,
            HandoffOutcome.LOST,
        }:
            raise _refuse("CONFLICT", "Esta passagem já foi encerrada com desfecho.")
        try:
            await self.handoffs.record_outcome(
                self.actor.tenant_id, handoff_id, outcome, self.actor.user_id,
                as_manager=self.actor.is_manager, notes=notes.strip() if notes else None,
            )  # fmt: skip
        except HandoffPermissionError as exc:
            raise _refuse("FORBIDDEN", MSG_OUTCOME_NOT_YOURS) from exc
        except HandoffStateError as exc:
            raise _refuse("NOT_FOUND", NOT_FOUND_HANDOFF) from exc
        return await self.handoff_row(handoff_id)

    # --- Conversa -----------------------------------------------------------------------------

    async def load(self, conversation_id: uuid.UUID) -> ConversationView:
        async with self.db() as session:
            row = (
                await session.execute(
                    select(Conversation, Contact)
                    .join(Contact, Contact.id == Conversation.contact_id)
                    .where(Conversation.id == conversation_id)
                )
            ).first()
            if row is None:
                raise _refuse("NOT_FOUND", NOT_FOUND_CONVERSATION)
            handoffs = await load_rows(
                session,
                handoff_query()
                .where(Handoff.conversation_id == conversation_id)
                .order_by(Handoff.created_at.desc()),
            )
            received = func.coalesce(Message.external_timestamp, Message.created_at)
            last_inbound = await session.scalar(
                select(func.max(received)).where(
                    Message.conversation_id == conversation_id,
                    Message.direction == Direction.INBOUND,
                )
            )
        mine = any(r.handoff.assumed_by == self.actor.user_id for r in handoffs)
        if not can_see_conversation(is_manager=self.actor.is_manager, assumed_by_me=mine):
            raise _refuse("FORBIDDEN", MSG_NOT_YOURS_CONVERSATION)
        latest = handoffs[0] if handoffs else None
        return ConversationView(row[0], row[1], latest, mine, last_inbound)

    def reply_block(self, conv: ConversationView) -> Denied | None:
        """Por que esta pessoa não responde agora (`None` = pode), sem a janela de 24 h."""
        return reply_denied(
            tenant_status=self.actor.tenant.status, handoff_status=conv.handoff_status,
            is_manager=self.actor.is_manager, assumed_by_me=conv.latest_is(self.actor.user_id),
            opted_out=conv.contact.opted_out_at is not None,
        )  # fmt: skip

    def _check_reply(self, conv: ConversationView, *, freeform: bool) -> None:
        denied = self.reply_block(conv) or (
            freeform_denied(conv.window(self.now)) if freeform else None
        )
        if denied is not None:
            raise DeskError(denied)

    async def messages(
        self, conversation_id: uuid.UUID, before_id: uuid.UUID | None = None
    ) -> MessagePage:
        await self.load(conversation_id)
        query = select(Message).where(Message.conversation_id == conversation_id)
        async with self.db() as session:
            if before_id is not None:
                pivot = await session.get(Message, before_id)
                if pivot is None or pivot.conversation_id != conversation_id:
                    raise _refuse("NOT_FOUND", "Mensagem não encontrada nesta conversa.")
                query = query.where(
                    func.row(Message.created_at, Message.id) < func.row(pivot.created_at, pivot.id)
                )
            rows = list(
                await session.scalars(
                    query.order_by(Message.created_at.desc(), Message.id.desc()).limit(PAGE + 1)
                )
            )
            page = list(reversed(rows[:PAGE]))
            names = await user_names(
                session, {m.sent_by_user_id for m in page if m.sent_by_user_id}
            )
            files = await _media_of(session, [m.id for m in page])
        return MessagePage(page, names, len(rows) > PAGE, files)

    async def message(
        self, message_id: uuid.UUID
    ) -> tuple[Message, dict[uuid.UUID, str], ConversationMedia | None]:
        async with self.db() as session:
            found = await session.get(Message, message_id)
            if found is None:
                raise _refuse("NOT_FOUND", "Mensagem não encontrada nesta conversa.")
            names = await user_names(session, {self.actor.user_id})
            files = await _media_of(session, [found.id])
        return found, names, files.get(found.id)

    def templates(self, conv: ConversationView) -> list[guest_templates.GuestTemplate]:
        return list(guest_templates.for_channel(conv.contact.channel))

    async def _existing(
        self, conversation_id: uuid.UUID, client_id: uuid.UUID | None
    ) -> uuid.UUID | None:
        """Envio repetido com o mesmo `client_id`: a mensagem já gravada."""
        if client_id is None:
            return None
        async with self.db() as session:
            found: Message | None = await session.scalar(
                select(Message).where(Message.client_id == client_id)
            )
        if found is None:
            return None
        if found.conversation_id != conversation_id:
            raise _refuse("CONFLICT", "Este envio pertence a outra conversa.")
        return found.id

    @asynccontextmanager
    async def _send_lock(self, client_id: uuid.UUID | None) -> AsyncIterator[None]:
        """Trava curta contra o duplo toque (o índice único do `client_id` é a garantia final)."""
        if client_id is None:
            yield
            return
        key = f"app:send:{self.actor.tenant_id}:{client_id}"
        if not await self.redis.set(key, "1", nx=True, ex=SEND_LOCK_SECONDS):
            raise _refuse("CONFLICT", "Este envio já está em andamento.")
        try:
            yield
        finally:
            await self.redis.delete(key)

    def _audit(self, **extra: str) -> dict[str, Any]:
        return {"user_id": str(self.actor.user_id), "via": self.actor.via, **extra}

    async def _failed(
        self, conv: ConversationView, text: str, exc: GatewayError, *, kind: str, author: Author,
        event_type: str, extra: dict[str, str] | None = None, image: OutboundImage | None = None,
    ) -> uuid.UUID:  # fmt: skip
        """O canal recusou: a mensagem fica gravada como `failed`, com o motivo (sem PII)."""
        delivery = Delivery(f"{self.actor.via}-failed:{uuid.uuid4()}", "failed",
                            mask_pii(str(exc))[:200])  # fmt: skip
        return await record_outbound(
            self.sessions, self.actor.tenant_id, conv.conversation.id, text, delivery,
            now=self.now, event_type=event_type, audit_payload=self._audit(**(extra or {})),
            snapshot_hash=None, audit_text=None, author=author, kind=kind, image=image,
        )  # fmt: skip

    async def _deliver(
        self, conv: ConversationView, text: str, author: Author, event_type: str,
        image: OutboundImage | None = None,
    ) -> uuid.UUID:  # fmt: skip
        try:
            _, message_id = await deliver_reply(
                self.sessions, self.gateway, self.keyring, tenant_id=self.actor.tenant_id,
                conversation_id=conv.conversation.id, text=text, event_type=event_type,
                audit_payload=self._audit(), snapshot_hash=None, now=self.now,
                telegram=self.telegram, author=author, image=image,
            )  # fmt: skip
        except RecipientUnavailableError as exc:
            raise _refuse("CONFLICT", MSG_RECIPIENT_GONE) from exc
        except ChannelMissingError as exc:
            raise _refuse("CONFLICT", MSG_CHANNEL_OFF) from exc
        except GatewayError as exc:
            kind = MessageKind.IMAGE.value if image is not None else MessageKind.TEXT.value
            return await self._failed(conv, text, exc, kind=kind, author=author,
                                      event_type=event_type, image=image)  # fmt: skip
        return message_id

    # --- Imagens (D101) -----------------------------------------------------------------------

    def _media_storage(self) -> MediaStorage:
        if self.storage is None:  # pragma: no cover - erro de montagem do processo
            raise RuntimeError("MediaStorage não configurado neste processo")
        return self.storage

    async def send_image(
        self, conversation_id: uuid.UUID, content: bytes, caption: str | None,
        client_id: uuid.UUID,
    ) -> uuid.UUID:  # fmt: skip
        """Imagem da equipe ao cliente: mesma regra do texto livre (papel, situação da
        imobiliária, janela de 24 h, `client_id`), depois o arquivo (tipo pelos magic bytes,
        5 MB, sem EXIF/GPS), o disco e o canal. Repetir o `client_id` devolve a mesma mensagem."""
        existing = await self._existing(conversation_id, client_id)
        if existing is not None:
            return existing
        conv = await self.load(conversation_id)
        caption = (caption or "").strip()
        problem = media.caption_problem(caption)
        if problem:
            raise _refuse("VALIDATION_ERROR", problem)
        self._check_reply(conv, freeform=True)
        try:
            clean = await asyncio.to_thread(media.sanitize, content)
        except media.MediaRejectedError as exc:
            raise DeskError(Denied(exc.code, exc.status, exc.message)) from exc
        async with self._send_lock(client_id):
            image = await self._store(clean)
            try:
                return await self._deliver(
                    conv, caption, Author(self.actor.user_id, client_id=client_id),
                    f"{self.actor.via}_image_sent", image=image,
                )  # fmt: skip
            except BaseException:
                await self._media_storage().delete(self.actor.tenant_id, image.storage_key)
                raise

    async def _store(self, clean: media.CleanImage) -> OutboundImage:
        media_id = uuid.uuid4()
        key = storage_key(self.actor.tenant_id, media_id, clean.extension)
        await self._media_storage().save(self.actor.tenant_id, key, clean.content)
        return OutboundImage(
            media_id=media_id, storage_key=key, mime_type=clean.mime_type, sha256=clean.sha256,
            expires_at=media.expires_at(self.now, self.media_retention_days),
            content=clean.content,
        )  # fmt: skip

    async def media_file(self, media_id: uuid.UUID) -> MediaFile:
        """Imagem pelo endpoint autenticado: RLS (outra imobiliária não acha) e o mesmo papel
        que lê a conversa (corretor só a da passagem dele). Expurgada: só o registro."""
        async with self.db() as session:
            record = await session.get(ConversationMedia, media_id)
        if record is None:
            raise _refuse("NOT_FOUND", NOT_FOUND_MEDIA)
        await self.load(record.conversation_id)
        if record.purged_at is not None:
            return MediaFile(record, b"")
        try:
            content = await self._media_storage().load(self.actor.tenant_id, record.storage_key)
        except MediaStorageError as exc:
            raise _refuse("NOT_FOUND", NOT_FOUND_MEDIA) from exc
        return MediaFile(record, content)

    async def send_text(
        self, conversation_id: uuid.UUID, text: str, client_id: uuid.UUID
    ) -> uuid.UUID:
        """Texto livre da equipe. Repetir com o mesmo `client_id` devolve a mesma mensagem."""
        existing = await self._existing(conversation_id, client_id)
        if existing is not None:
            return existing
        conv = await self.load(conversation_id)
        text = text.strip()
        problem = text_problem(text)
        if problem:
            raise _refuse("VALIDATION_ERROR", problem)
        self._check_reply(conv, freeform=True)
        async with self._send_lock(client_id):
            return await self._deliver(
                conv, text, Author(self.actor.user_id, client_id=client_id),
                f"{self.actor.via}_message_sent",
            )  # fmt: skip

    async def send_template(
        self, conversation_id: uuid.UUID, name: str, client_id: uuid.UUID | None = None
    ) -> uuid.UUID:
        """Modelo aprovado pela Meta (fora da janela de 24 h), com o nome da imobiliária."""
        existing = await self._existing(conversation_id, client_id)
        if existing is not None:
            return existing
        conv = await self.load(conversation_id)
        chosen = guest_templates.BY_NAME.get(name)
        if chosen is None or chosen not in guest_templates.for_channel(conv.contact.channel):
            raise _refuse("VALIDATION_ERROR", "Modelo indisponível para esta conversa.")
        self._check_reply(conv, freeform=False)
        async with self._send_lock(client_id):
            return await self._template(
                conv, chosen, Author(self.actor.user_id, client_id=client_id)
            )

    async def _template(
        self, conv: ConversationView, chosen: guest_templates.GuestTemplate, author: Author
    ) -> uuid.UUID:
        tenant = self.actor.tenant
        text = chosen.preview(tenant.name)
        phone = (conv.contact.phone_e164 or "").removeprefix("+")
        if not phone:
            raise _refuse("CONFLICT", MSG_RECIPIENT_GONE)
        event_type = f"{self.actor.via}_template_sent"
        delivery = Delivery(simulated_external_id(), SIMULATED_STATUS, simulated=True)
        try:
            if not is_simulated_phone(conv.contact.phone_e164):  # simulador nunca sai para a Meta
                async with self.db() as session:
                    channel = await channel_for(session, tenant.id, self.keyring)
                external = await self.gateway.send_template(
                    channel, phone, chosen.name, [tenant.name]
                )
                delivery = Delivery(external, "sent")
        except ChannelMissingError as exc:
            raise _refuse("CONFLICT", MSG_NUMBER_OFF) from exc
        except GatewayError as exc:
            return await self._failed(
                conv, text, exc, kind=MessageKind.TEMPLATE.value, author=author,
                event_type=event_type, extra={"template": chosen.name},
            )  # fmt: skip
        return await record_outbound(
            self.sessions, tenant.id, conv.conversation.id, text, delivery,
            now=self.now, event_type=event_type, audit_payload=self._audit(template=chosen.name),
            snapshot_hash=None, audit_text=None, author=author, kind=MessageKind.TEMPLATE.value,
        )  # fmt: skip

    async def send_card(
        self, conversation_id: uuid.UUID, code: str, client_id: uuid.UUID | None = None
    ) -> uuid.UUID:
        """Ficha do imóvel da planilha aprovada, montada só pelo template do servidor."""
        existing = await self._existing(conversation_id, client_id)
        if existing is not None:
            return existing
        conv = await self.load(conversation_id)
        self._check_reply(conv, freeform=True)
        wanted = code.strip().upper()
        prop = await self._property(wanted)
        if prop is None:
            raise _refuse("NOT_FOUND", f"Imóvel {wanted} não está na planilha aprovada.")
        text = render_brief(prop.to_data(), self._modalities())
        async with self._send_lock(client_id):
            return await self._deliver(
                conv, text, Author(self.actor.user_id, client_id=client_id),
                f"{self.actor.via}_property_card_sent",
            )  # fmt: skip

    def _modalities(self) -> list[Modality]:
        return [Modality(m) for m in self.actor.tenant.modalities]

    async def _property(self, code: str) -> Property | None:
        snapshot = self.actor.tenant.active_snapshot_id
        if snapshot is None:
            return None
        async with self.db() as session:
            found: Property | None = await session.scalar(
                select(Property).where(Property.snapshot_id == snapshot, Property.code == code)
            )
        return found

    async def find_properties(self, text: str) -> list[Property]:
        """Busca rápida no catálogo aprovado (código, título ou bairro, sem acento)."""
        snapshot = self.actor.tenant.active_snapshot_id
        if snapshot is None or not text.strip():
            return []
        async with self.db() as session:
            props = list(
                await session.scalars(
                    select(Property).where(Property.snapshot_id == snapshot).order_by(Property.code)
                )
            )
        query, enabled = CatalogFilter(text), self._modalities()
        return [p for p in props if matches(p.to_data(), query, enabled, None)][:PROPERTY_RESULTS]

    async def resume(self, conversation_id: uuid.UUID) -> None:
        """Devolver ao assistente (D087): gestor, qualquer uma; corretor, só a que assumiu."""
        await self.load(conversation_id)
        try:
            async with self.db() as session:
                await takeover.resume(
                    session, self.actor.tenant_id, conversation_id, user_id=self.actor.user_id,
                    manager=self.actor.is_manager, now=self.now,
                )  # fmt: skip
        except takeover.TakeoverPermissionError as exc:
            raise _refuse("FORBIDDEN", str(exc)) from exc


async def _media_of(
    session: AsyncSession, message_ids: list[uuid.UUID]
) -> dict[uuid.UUID, ConversationMedia]:
    if not message_ids:
        return {}
    rows = await session.scalars(
        select(ConversationMedia).where(ConversationMedia.message_id.in_(message_ids))
    )
    return {row.message_id: row for row in rows}
