"""Ingestão do webhook: grava as mensagens e agenda o processamento (SPEC, seção 3, passos 1-2).

Idempotente pelo ID externo (RF01): a mesma mensagem reenviada pela Meta é
gravada e agendada uma vez só. O commit no banco acontece antes do agendamento,
para o worker sempre encontrar a mensagem.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.whatsapp_webhook import EchoMessage, InboundMessage, StatusUpdate, WebhookBatch
from app.core import app_events
from app.core.audit import append_audit
from app.core.logging import bind_context, get_logger
from app.core.masking import mask_pii
from app.core.rls import route_session, tenant_session
from app.domain.privacy import default_notice, notice_hash
from app.models import Contact, Conversation, Handoff, Message, PrivacyNotice, Tenant, TenantRoute
from app.models.enums import ConversationStatus, Direction, HandoffStatus, MessageOrigin
from app.workers.queue import RateDecision, WorkQueue, conversation_key

log = get_logger(__name__)

NOTICE_JOB = "rate_limit_notice"
TAKEOVER_CHOICES: Final = (30, 60, 120, 240, 1440)
"""D087: minutos de silêncio após resposta pelo app; o padrão (1440 = 24 h) é o do RF11."""


@dataclass
class IngestResult:
    stored: int = 0
    duplicates: int = 0
    unknown_number: int = 0
    scheduled: int = 0
    silenced: int = 0
    echoes: int = 0
    statuses: int = 0


def e164(wa_id: str) -> str:
    return f"+{wa_id}"


async def _route(
    sessions: async_sessionmaker[AsyncSession], phone_number_id: str
) -> uuid.UUID | None:
    async with route_session(sessions, "whatsapp", phone_number_id) as session:
        tenant_id: uuid.UUID | None = await session.scalar(
            select(TenantRoute.tenant_id).where(
                TenantRoute.channel == "whatsapp", TenantRoute.external_id == phone_number_id
            )
        )
    return tenant_id


async def _upsert_contact(
    session: AsyncSession, tenant_id: uuid.UUID, wa_id: str, profile_name: str | None
) -> tuple[uuid.UUID, bool]:
    """Devolve (id do contato, é novo?)."""
    statement = (
        insert(Contact)
        .values(tenant_id=tenant_id, phone_e164=e164(wa_id), profile_name=profile_name)
        .on_conflict_do_nothing(index_elements=["tenant_id", "phone_e164"])
        .returning(Contact.id)
    )
    created = await session.scalar(statement)
    if created is not None:
        return created, True
    existing = await session.scalar(
        select(Contact.id).where(Contact.tenant_id == tenant_id, Contact.phone_e164 == e164(wa_id))
    )
    if existing is None:  # pragma: no cover - corrida já resolvida pelo ON CONFLICT
        raise RuntimeError("contato não encontrado após inserção")
    return existing, False


@dataclass(frozen=True)
class ChannelContact:
    """Hóspede de canal sem telefone (Telegram, D061): identificado pelo id no canal."""

    channel: str
    channel_id: uuid.UUID
    external_user_id: str = field(repr=False)
    profile_name: str | None = field(default=None, repr=False)


async def _upsert_channel_contact(
    session: AsyncSession, tenant_id: uuid.UUID, ref: ChannelContact
) -> tuple[uuid.UUID, bool]:
    statement = (
        insert(Contact)
        .values(
            tenant_id=tenant_id,
            channel=ref.channel,
            channel_id=ref.channel_id,
            external_user_id=ref.external_user_id,
            profile_name=ref.profile_name,
        )
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "channel_id", "external_user_id"],
            index_where=Contact.external_user_id.is_not(None),
        )
        .returning(Contact.id)
    )
    created = await session.scalar(statement)
    if created is not None:
        return created, True
    existing = await session.scalar(
        select(Contact.id).where(
            Contact.channel_id == ref.channel_id, Contact.external_user_id == ref.external_user_id
        )
    )
    if existing is None:  # pragma: no cover - corrida já resolvida pelo ON CONFLICT
        raise RuntimeError("contato não encontrado após inserção")
    return existing, False


async def _open_conversation(
    session: AsyncSession, tenant_id: uuid.UUID, contact_id: uuid.UUID
) -> uuid.UUID:
    current = await session.scalar(
        select(Conversation.id)
        .where(
            Conversation.contact_id == contact_id, Conversation.status != ConversationStatus.CLOSED
        )
        .order_by(Conversation.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if current is not None:
        return current
    notice_id = await current_notice_id(session, tenant_id)
    conversation = Conversation(
        tenant_id=tenant_id, contact_id=contact_id, privacy_notice_id=notice_id
    )
    session.add(conversation)
    await session.flush()
    return conversation.id


async def current_notice_id(session: AsyncSession, tenant_id: uuid.UUID) -> uuid.UUID:
    """RF02: o aviso de privacidade vigente da imobiliária, o mesmo que vai no link da 1ª resposta.

    A conversa guarda a versão exata (texto imutável com hash) que o titular recebeu. A imobiliária
    sem aviso (criada antes do onboarding gravar a v1) ganha a v1 com o texto padrão; a corrida
    entre dois primeiros contatos cai no ON CONFLICT e as duas conversas apontam para a mesma v1.
    """
    latest = select(PrivacyNotice.id).where(PrivacyNotice.tenant_id == tenant_id)
    found = await session.scalar(latest.order_by(PrivacyNotice.version.desc()).limit(1))
    if found is not None:
        return found
    name = await session.scalar(select(Tenant.name).where(Tenant.id == tenant_id))
    content = default_notice(name or "")
    await session.execute(
        insert(PrivacyNotice)
        .values(tenant_id=tenant_id, version=1, content=content, content_hash=notice_hash(content))
        .on_conflict_do_nothing(index_elements=["tenant_id", "version"])
    )
    created = await session.scalar(latest.order_by(PrivacyNotice.version.desc()).limit(1))
    if created is None:  # pragma: no cover - a v1 acabou de ser gravada nesta transação
        raise RuntimeError("aviso de privacidade não encontrado após inserção")
    return created


async def _insert_message(session: AsyncSession, values: dict[str, object]) -> uuid.UUID | None:
    statement = (
        insert(Message)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "external_id"],
            index_where=Message.external_id.is_not(None),
        )
        .returning(Message.id)
    )
    message_id: uuid.UUID | None = await session.scalar(statement)
    return message_id


def _notify_app(
    session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID,
    message_id: uuid.UUID, sender: str,
) -> None:  # fmt: skip
    """Tempo real do app (D098): só ids, depois do commit."""
    app_events.emit(session, app_events.AppEvent(
        tenant_id, app_events.MESSAGE_NEW,
        {"conversation_id": str(conversation_id), "message_id": str(message_id), "from": sender},
        audience=app_events.CONVERSATION, ref=str(conversation_id),
    ))  # fmt: skip


async def _store_inbound(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    msg: InboundMessage,
    now: datetime,
    contact: ChannelContact | None = None,
) -> tuple[uuid.UUID, uuid.UUID, bool] | None:
    """Grava a mensagem; `None` se já existia. Devolve (contato, conversa, contato novo?)."""
    async with tenant_session(sessions, tenant_id) as session:
        if contact is None:
            contact_id, is_new = await _upsert_contact(
                session, tenant_id, msg.wa_id, msg.profile_name
            )
        else:
            contact_id, is_new = await _upsert_channel_contact(session, tenant_id, contact)
        conversation_id = await _open_conversation(session, tenant_id, contact_id)
        inserted = await _insert_message(
            session,
            {
                "tenant_id": tenant_id,
                "conversation_id": conversation_id,
                "direction": Direction.INBOUND,
                "kind": msg.kind,
                "external_id": msg.external_id,
                "body": msg.text,
                "media_ref": msg.media_id,
                "external_timestamp": msg.timestamp,
                "origin": MessageOrigin.GUEST,
            },
        )
        if inserted is None:
            return None
        # Trilha imutável: a mensagem pode ser anonimizada depois; o fato de ter chegado, não.
        await append_audit(
            session, tenant_id=tenant_id, conversation_id=conversation_id,
            event_type="message_received",
            payload={"message_id": str(inserted), "kind": msg.kind,
                     "at": msg.timestamp.isoformat()},
        )  # fmt: skip
        _notify_app(session, tenant_id, conversation_id, inserted, "lead")
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                last_message_at=now,
                first_inbound_at=func.coalesce(Conversation.first_inbound_at, now),
            )
        )
    return contact_id, conversation_id, is_new


async def _store_echo(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    echo: EchoMessage,
    now: datetime,
    *,
    mute: bool = False,
) -> bool:
    async with tenant_session(sessions, tenant_id) as session:
        contact_id, _ = await _upsert_contact(session, tenant_id, echo.to_wa_id, None)
        conversation_id = await _open_conversation(session, tenant_id, contact_id)
        inserted = await _insert_message(
            session,
            {
                "tenant_id": tenant_id,
                "conversation_id": conversation_id,
                "direction": Direction.OUTBOUND,
                "kind": echo.kind,
                "external_id": echo.external_id,
                "body": echo.text,
                "external_timestamp": echo.timestamp,
                "origin": MessageOrigin.BUSINESS_APP,
            },
        )
        if inserted is not None:
            await append_audit(
                session, tenant_id=tenant_id, conversation_id=conversation_id,
                event_type="business_app_message",
                payload={"message_id": str(inserted), "kind": echo.kind, "muted": mute},
            )  # fmt: skip
            _notify_app(session, tenant_id, conversation_id, inserted, "agent")
            values: dict[str, object] = {"last_message_at": now}
            if mute:
                # RF11 por eco: só com WHATSAPP_ECHO_MUTE=true (coexistência comprovada). Só esta
                # conversa fica em silêncio, pelo tempo escolhido pela imobiliária (D087).
                minutes = await session.scalar(
                    select(Tenant.human_takeover_minutes).where(Tenant.id == tenant_id)
                )
                values.update(
                    muted_until=now + timedelta(minutes=minutes or 1440),
                    status=ConversationStatus.HUMAN,
                )
                await session.execute(
                    update(Handoff)
                    .where(
                        Handoff.conversation_id == conversation_id,
                        Handoff.status == HandoffStatus.OPEN,
                    )
                    .values(status=HandoffStatus.ASSUMED, assumed_at=now, assumed_via="echo")
                )
            await session.execute(
                update(Conversation).where(Conversation.id == conversation_id).values(**values)
            )
    return inserted is not None


STATUS_RANK: Final = {"sent": 1, "delivered": 2, "read": 3, "failed": 4}
"""A Meta pode mandar os status fora de ordem; só avançamos (lida não volta a entregue)."""


async def _store_status(
    sessions: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, status: StatusUpdate
) -> bool:
    """Atualiza a mensagem de saída pelo wamid e registra a mudança na trilha imutável."""
    async with tenant_session(sessions, tenant_id) as session:
        message = await session.scalar(
            select(Message)
            .where(Message.external_id == status.external_id,
                   Message.direction == Direction.OUTBOUND)
            .with_for_update()
        )  # fmt: skip
        if message is None:
            return False
        current = STATUS_RANK.get(message.delivery_status or "", 0)
        if STATUS_RANK[status.status] <= current:
            return False
        reason = mask_pii(status.error_title)[:200] if status.error_title else None
        message.delivery_status, message.delivery_status_at = status.status, status.timestamp
        message.delivery_error_code, message.delivery_error = status.error_code, reason
        payload: dict[str, object] = {"message_id": str(message.id), "status": status.status,
                                      "at": status.timestamp.isoformat()}  # fmt: skip
        if status.error_code is not None:
            payload.update(error_code=status.error_code, error=reason)
        await append_audit(
            session, tenant_id=tenant_id, conversation_id=message.conversation_id,
            event_type="delivery_status", payload=payload,
        )  # fmt: skip
    if status.status == "failed":
        log.warning("entrega_falhou", error_code=status.error_code, motivo=reason)
    return True


async def _ingest_inbound(
    msg: InboundMessage,
    result: IngestResult,
    *,
    tenant_id: uuid.UUID,
    sessions: async_sessionmaker[AsyncSession],
    queue: WorkQueue,
    now: datetime,
    contact: ChannelContact | None = None,
) -> None:
    """Grava uma mensagem de entrada e agenda o processamento (debounce e limite anti-abuso)."""
    stored = await _store_inbound(sessions, tenant_id, msg, now, contact)
    if stored is None:
        result.duplicates += 1
        return
    contact_id, conversation_id, is_new = stored
    result.stored += 1
    # Cota por imobiliária (D066): se o tenant estourou a janela de 60 s, a mensagem fica
    # guardada mas não é agendada — sem aviso educado (a proteção é contra flood, não
    # contra um hóspede específico).
    allowed = await queue.tenant_allowed(tenant_id)
    key = conversation_key(tenant_id, conversation_id)
    decision = await queue.register_inbound(tenant_id, contact_id, msg.external_id)
    if not allowed:
        result.silenced += 1
        log.warning("cota_por_imobiliaria_atingida", conversation_id=str(conversation_id))
        return
    if decision is RateDecision.OK:
        await queue.schedule(key, priority=is_new)
        result.scheduled += 1
    elif decision is RateDecision.JUST_SILENCED:
        await queue.enqueue(NOTICE_JOB, key, priority=True)
        result.silenced += 1
        log.warning("limite_anti_abuso_atingido", conversation_id=str(conversation_id))
    else:
        result.silenced += 1


async def ingest_for_tenant(
    msg: InboundMessage,
    *,
    tenant_id: uuid.UUID,
    sessions: async_sessionmaker[AsyncSession],
    queue: WorkQueue,
    now: datetime,
) -> IngestResult:
    """Mesmo caminho do webhook, para uma imobiliária já conhecida (simulador do operador):
    dispensa a rota pelo `phone_number_id`, então funciona também sem número conectado."""
    bind_context(tenant_id=str(tenant_id))
    result = IngestResult()
    await _ingest_inbound(msg, result, tenant_id=tenant_id, sessions=sessions, queue=queue, now=now)
    log.info("mensagem_simulada_recebida", stored=result.stored, scheduled=result.scheduled)
    return result


async def ingest_channel_message(
    msg: InboundMessage,
    contact: ChannelContact,
    *,
    tenant_id: uuid.UUID,
    sessions: async_sessionmaker[AsyncSession],
    queue: WorkQueue,
    now: datetime,
) -> IngestResult:
    """Telegram (e futuros canais sem telefone): mesmo caminho do WhatsApp — gravação
    idempotente pelo `external_id`, debounce, limite anti-abuso e o mesmo worker."""
    bind_context(tenant_id=str(tenant_id))
    result = IngestResult()
    await _ingest_inbound(
        msg, result, tenant_id=tenant_id, sessions=sessions, queue=queue, now=now, contact=contact
    )
    log.info(
        "mensagem_canal_recebida", channel=contact.channel, stored=result.stored,
        duplicates=result.duplicates, scheduled=result.scheduled,
    )  # fmt: skip
    return result


async def ingest_batch(
    batch: WebhookBatch,
    *,
    sessions: async_sessionmaker[AsyncSession],
    queue: WorkQueue,
    now: datetime,
    echo_mute: bool = False,
) -> IngestResult:
    result = IngestResult()
    routes: dict[str, uuid.UUID | None] = {}

    async def route(phone_number_id: str) -> uuid.UUID | None:
        if phone_number_id not in routes:
            routes[phone_number_id] = await _route(sessions, phone_number_id)
        return routes[phone_number_id]

    for msg in batch.messages:
        tenant_id = await route(msg.phone_number_id)
        if tenant_id is None:
            result.unknown_number += 1
            log.warning("webhook_numero_desconhecido", phone_number_id=msg.phone_number_id)
            continue
        bind_context(tenant_id=str(tenant_id))
        await _ingest_inbound(
            msg, result, tenant_id=tenant_id, sessions=sessions, queue=queue, now=now
        )

    for status in batch.statuses:
        tenant_id = await route(status.phone_number_id)
        if tenant_id is not None and await _store_status(sessions, tenant_id, status):
            result.statuses += 1

    for echo in batch.echoes:
        tenant_id = await route(echo.phone_number_id)
        if tenant_id is not None and await _store_echo(
            sessions, tenant_id, echo, now, mute=echo_mute
        ):
            result.echoes += 1
    log.info(
        "webhook_processado",
        stored=result.stored,
        duplicates=result.duplicates,
        unknown_number=result.unknown_number,
        scheduled=result.scheduled,
        silenced=result.silenced,
        echoes=result.echoes,
        statuses=result.statuses,
        discarded=batch.discarded,
    )
    return result
