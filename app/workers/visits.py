"""Visita: confirmação e recusa pelo corretor, nova oferta ao cliente (D085 etapa 4, D089).

- **Confirmar** ("1" no WhatsApp ou o painel): o pré-agendamento vira `confirmed` com quem e
  quando; o evento vai para o Google Agenda do corretor (se conectado); o cliente recebe a
  confirmação, por template, quando o canal permite (seção 6 do spec da agenda).
- **Recusar** ("2" ou o painel): o horário é liberado (e o evento externo apagado, se havia);
  o cliente recebe novas opções livres de verdade (agenda interna + Google), sem o horário
  recusado, até `max_reoffers` vezes por passagem. Passado o limite, sem horário livre ou
  sem poder escrever ao cliente, a equipe combina direto e o gestor é avisado.

**Quando o cliente recebe mensagem:** WhatsApp só dentro da janela de 24 h desde a última
mensagem dele (a Cloud API não aceita texto livre fora dela); Telegram e chat do site sempre.
Imobiliária suspensa, arquivada, pausada ou em sombra: nada sai. Fora disso, o painel avisa
o corretor.
Todo texto ao cliente sai por template (`render`), sem IA, e grava `audit_log`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.telegram import TelegramGateway
from app.adapters.whatsapp import GatewayError, WhatsAppGateway
from app.core import app_events
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import agenda as agenda_rules
from app.domain import notices, render, visit_chat
from app.domain.agenda import Settings
from app.domain.simulation import is_simulated_phone
from app.domain.state import load_state
from app.models import (
    Booking,
    Contact,
    Conversation,
    Handoff,
    Message,
    Property,
    Resource,
    Tenant,
    TenantMember,
)
from app.models.enums import ConversationStatus, Direction, TenantStatus
from app.workers import agenda
from app.workers.brokers import managers_to_copy
from app.workers.calendar_sync import CalendarSync
from app.workers.channel import ChannelMissingError, channel_for
from app.workers.channels import TELEGRAM, WEB
from app.workers.responder import RecipientUnavailableError, send_reply

log = get_logger(__name__)

WHATSAPP_WINDOW: Final = timedelta(hours=24)
LIMIT, NO_SLOT, UNREACHABLE = "limit", "no_slot", "unreachable"
ESCALATION_LINES: Final = {
    LIMIT: notices.CLIENT_TEAM_SCHEDULES,
    NO_SLOT: notices.CLIENT_NO_OTHER_SLOT,
    UNREACHABLE: notices.CLIENT_UNREACHABLE_TEAM,
}
Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def visit_updated(tenant_id: uuid.UUID, booking_id: uuid.UUID) -> app_events.AppEvent:
    """`visita.atualizada` para o app (D098): dono da visita e gestores."""
    return app_events.AppEvent(
        tenant_id,
        app_events.VISIT_UPDATED,
        {"visit_id": str(booking_id)},
        audience=app_events.VISIT,
        ref=str(booking_id),
    )


@dataclass(frozen=True)
class VisitOutcome:
    """O que aconteceu, para a resposta ao corretor (WhatsApp) e o aviso do painel."""

    booking_id: uuid.UUID
    start: datetime
    client_notified: bool = False
    google: bool = False
    reoffered: bool = False
    escalated: bool = False
    why: str | None = None
    """Por que a equipe combina (`LIMIT`, `NO_SLOT` ou `UNREACHABLE`); só com `escalated`."""

    @property
    def label(self) -> str:
        return visit_chat.long_label(self.start)

    def client_line(self) -> str:
        if self.reoffered:
            return notices.CLIENT_REOFFERED
        if self.escalated:
            return ESCALATION_LINES.get(self.why or "", notices.CLIENT_TEAM_SCHEDULES)
        return notices.CLIENT_NOTIFIED if self.client_notified else notices.CLIENT_NOT_NOTIFIED


@dataclass(frozen=True)
class _Visit:
    """Dados de uma visita lidos numa transação curta."""

    booking_id: uuid.UUID
    tenant_name: str
    conversation_id: uuid.UUID | None
    handoff_id: uuid.UUID | None
    property_code: str | None
    property_title: str | None
    start: datetime
    can_message: bool
    settings: Settings


class VisitService:
    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], gateway: WhatsAppGateway,
        keyring: Keyring, calendars: CalendarSync | None, public_base_url: str,
        telegram: TelegramGateway | None = None, clock: Clock = _utcnow,
    ) -> None:  # fmt: skip
        self.sessions, self.gateway, self.keyring = sessions, gateway, keyring
        self.calendars, self.telegram, self.clock = calendars, telegram, clock
        self.public_base_url = public_base_url.rstrip("/")

    # --- Confirmar -------------------------------------------------------------------------

    async def confirm(
        self, tenant_id: uuid.UUID, booking_id: uuid.UUID, user_id: uuid.UUID, *, via: str
    ) -> VisitOutcome:
        """Levanta `agenda.AgendaError` com a mensagem para o corretor."""
        now = self.clock()
        booking, changed = await agenda.confirm_changed(
            self.sessions, tenant_id, booking_id, user_id=user_id, now=now
        )
        google = False
        if self.calendars is not None:
            google = await self.calendars.publish(
                tenant_id, booking_id, self._panel_url(booking.handoff_id)
            )
        if not changed:  # repetição: nada de novo ao cliente
            return VisitOutcome(booking_id, booking.starts_at, client_notified=True, google=google)
        visit = await self._load(tenant_id, booking_id, now)
        notified = await self._tell_client(
            tenant_id, visit, render.visit_confirmed(visit.property_code, visit.start),
            event_type="visit_confirmed_sent", via=via,
        )  # fmt: skip
        log.info("visita_confirmada_pelo_corretor", via=via, cliente_avisado=notified)
        await app_events.publish_now(visit_updated(tenant_id, booking_id))
        return VisitOutcome(booking_id, visit.start, client_notified=notified, google=google)

    # --- Recusar ---------------------------------------------------------------------------

    async def decline(
        self, tenant_id: uuid.UUID, booking_id: uuid.UUID, user_id: uuid.UUID, *, via: str
    ) -> VisitOutcome:
        now = self.clock()
        booking, declines = await agenda.decline(
            self.sessions, tenant_id, booking_id, user_id=user_id, now=now
        )
        if self.calendars is not None:
            await self.calendars.withdraw(tenant_id, booking_id)
        await app_events.publish_now(visit_updated(tenant_id, booking_id))
        visit = await self._load(tenant_id, booking_id, now)
        slots: list[agenda_rules.Slot] = []
        within_limit = declines <= visit.settings.max_reoffers
        if visit.can_message and within_limit:
            slots = await agenda.offer_slots(
                self.sessions, tenant_id, property_code=visit.property_code, now=now,
                calendars=self.calendars, exclude=[booking.starts_at],
            )  # fmt: skip
        if slots:
            starts = [s.start for s in slots]
            text = f"{render.VISIT_DECLINED} " + render.visit_offer(
                visit.property_code, visit.property_title, starts
            )
            sent = await self._tell_client(
                tenant_id, visit, text, event_type="visit_reoffer_sent", via=via, offered=starts,
            )  # fmt: skip
            if sent:
                return VisitOutcome(booking_id, visit.start, client_notified=True, reoffered=True)
        why = _escalation_reason(within_limit=within_limit, reachable=visit.can_message,
                                 had_slots=bool(slots))  # fmt: skip
        await self._escalate(tenant_id, visit, declines=declines, via=via, why=why)
        return VisitOutcome(booking_id, visit.start, escalated=True,
                            client_notified=visit.can_message, why=why)  # fmt: skip

    async def _escalate(
        self, tenant_id: uuid.UUID, visit: _Visit, *, declines: int, via: str, why: str
    ) -> None:
        """Sem nova oferta: a equipe combina o horário; o cliente é avisado (se der) e o gestor
        recebe a cópia da passagem com o motivo."""
        if visit.can_message:
            await self._tell_client(
                tenant_id, visit, render.VISIT_TEAM_WILL_SCHEDULE,
                event_type="visit_team_schedules_sent", via=via,
            )  # fmt: skip
        async with tenant_session(self.sessions, tenant_id) as session:
            await append_audit(
                session, tenant_id=tenant_id, conversation_id=visit.conversation_id,
                event_type="visit_reoffer_stopped",
                payload={"booking_id": str(visit.booking_id), "declines": declines,
                         "max_reoffers": visit.settings.max_reoffers,
                         "client_reachable": visit.can_message, "why": why},
            )  # fmt: skip
            managers = await managers_to_copy(session)
            try:
                channel = await channel_for(session, tenant_id, self.keyring)
            except ChannelMissingError:
                channel = None
        if channel is None:
            return
        summary = f"corretor recusou {declines} horário(s) de visita; combine com o cliente"
        for manager in managers:
            try:
                await self.gateway.send_template(
                    channel, manager.phone_e164.removeprefix("+"),
                    notices.HANDOFF_COPY_TO_MANAGER.name,
                    [visit.tenant_name, notices.reason_label("visit"), "(no painel)",
                     "a equipe", summary],
                )  # fmt: skip
            except GatewayError as exc:
                log.warning("aviso_gestor_visita_falhou", status=exc.status)

    # --- Novo pré-agendamento numa passagem que já existe ------------------------------------

    async def notify_rehold(
        self, tenant_id: uuid.UUID, handoff_id: uuid.UUID, booking_id: uuid.UUID
    ) -> bool:
        """Depois de uma nova oferta, o cliente escolheu outro horário: avisa o corretor dono da
        visita (mesmo template da passagem, com o horário e o "2" no resumo)."""
        async with tenant_session(self.sessions, tenant_id) as session:
            row = (await session.execute(
                select(Booking, Handoff, TenantMember.whatsapp_phone, Tenant.name)
                .join(Handoff, Handoff.id == Booking.handoff_id)
                .join(Resource, Resource.id == Booking.resource_id)
                .join(TenantMember, TenantMember.id == Resource.member_id)
                .join(Tenant, Tenant.id == Booking.tenant_id)
                .where(Booking.id == booking_id, Handoff.id == handoff_id)
            )).first()  # fmt: skip
            if row is None:
                return False
            booking, handoff, phone, tenant_name = row
            if handoff.clock_started_at is None or not phone:
                return False  # passagem nova (o despacho normal avisa) ou corretor sem WhatsApp
            try:
                channel = await channel_for(session, tenant_id, self.keyring)
            except ChannelMissingError:
                return False
            summary = notices.summary_text(
                {**(handoff.summary or {}),
                 "visita_pre_agendada": visit_chat.long_label(booking.starts_at)}
            )  # fmt: skip
        try:
            await self.gateway.send_template(
                channel, phone.removeprefix("+"), notices.HANDOFF_TO_BROKER.name,
                [tenant_name, notices.reason_label("visit"), "(no painel)", summary],
            )  # fmt: skip
        except GatewayError as exc:
            log.warning("aviso_novo_horario_falhou", status=exc.status)
            return False
        return True

    # --- Leitura ---------------------------------------------------------------------------

    async def _load(self, tenant_id: uuid.UUID, booking_id: uuid.UUID, now: datetime) -> _Visit:
        async with tenant_session(self.sessions, tenant_id) as session:
            booking = await session.get(Booking, booking_id)
            tenant = await session.get(Tenant, tenant_id)
            if booking is None or tenant is None:
                raise agenda.AgendaError("agendamento não encontrado")
            title = None
            if booking.property_code and tenant.active_snapshot_id:
                title = await session.scalar(
                    select(Property.title).where(
                        Property.snapshot_id == tenant.active_snapshot_id,
                        Property.code == booking.property_code,
                    )
                )
            can = await self._can_message(session, tenant, booking.conversation_id, now)
            return _Visit(
                booking.id, tenant.name, booking.conversation_id, booking.handoff_id,
                booking.property_code, title, booking.starts_at, can,
                Settings.from_json(tenant.agenda_config),
            )  # fmt: skip

    @staticmethod
    async def _can_message(
        session: AsyncSession, tenant: Tenant, conversation_id: uuid.UUID | None, now: datetime
    ) -> bool:
        if conversation_id is None or tenant.paused_at is not None:
            return False
        if tenant.status in {TenantStatus.SUSPENDED, TenantStatus.ARCHIVED, TenantStatus.SHADOW}:
            return False
        contact = await session.scalar(
            select(Contact).join(Conversation, Conversation.contact_id == Contact.id)
            .where(Conversation.id == conversation_id)
        )  # fmt: skip
        if contact is None or contact.opted_out_at is not None:
            return False
        if contact.channel in {TELEGRAM, WEB} or is_simulated_phone(contact.phone_e164):
            return True
        return await within_whatsapp_window(session, conversation_id, now)

    def _panel_url(self, handoff_id: uuid.UUID | None) -> str:
        return f"{self.public_base_url}/painel/passagens" + (
            f"#passagem-{handoff_id}" if handoff_id else ""
        )

    # --- Envio ao cliente ------------------------------------------------------------------

    async def _tell_client(
        self, tenant_id: uuid.UUID, visit: _Visit, text: str, *, event_type: str, via: str,
        offered: list[datetime] | None = None,
    ) -> bool:  # fmt: skip
        if not visit.can_message or visit.conversation_id is None:
            await self._record_silent(tenant_id, visit, event_type)
            return False
        await self._update_state(tenant_id, visit, offered)
        try:
            await send_reply(
                self.sessions, self.gateway, self.keyring,
                tenant_id=tenant_id, conversation_id=visit.conversation_id, text=text,
                event_type=event_type,
                audit_payload={"booking_id": str(visit.booking_id), "via": via},
                snapshot_hash=None, now=self.clock(), telegram=self.telegram,
            )  # fmt: skip
        except (GatewayError, ChannelMissingError, RecipientUnavailableError) as exc:
            log.warning("aviso_visita_ao_cliente_falhou", error_type=type(exc).__name__)
            return False
        return True

    async def _record_silent(self, tenant_id: uuid.UUID, visit: _Visit, event_type: str) -> None:
        async with tenant_session(self.sessions, tenant_id) as session:
            await append_audit(
                session, tenant_id=tenant_id, conversation_id=visit.conversation_id,
                event_type="visit_client_not_notified",
                payload={"booking_id": str(visit.booking_id), "would_send": event_type},
            )  # fmt: skip

    async def _update_state(
        self, tenant_id: uuid.UUID, visit: _Visit, offered: list[datetime] | None
    ) -> None:
        """Estado da conversa: nova oferta numerada (o cliente responde "2") ou visita mantida.
        Nova oferta devolve a conversa ao assistente, que lê a escolha."""
        if offered is None or visit.conversation_id is None:
            return
        async with tenant_session(self.sessions, tenant_id) as session:
            conversation = await session.get(Conversation, visit.conversation_id,
                                             with_for_update=True)  # fmt: skip
            if conversation is None:
                return
            state = load_state(conversation.state_json).model_copy(update={
                "offered_slots": offered, "offered_property": visit.property_code,
                "booking_id": None, "booking_start": None,
            })  # fmt: skip
            conversation.state_json = state.to_json()
            if conversation.status == ConversationStatus.HUMAN:
                conversation.status = ConversationStatus.ASSISTANT
                conversation.muted_until = self.clock()


def _escalation_reason(*, within_limit: bool, reachable: bool, had_slots: bool) -> str:
    """Limite de recusas atingido; sem horário livre; ou cliente fora de alcance (janela, pausa,
    sombra, PARAR, ou o envio da nova oferta falhou)."""
    if not within_limit:
        return LIMIT
    if reachable and not had_slots:
        return NO_SLOT
    return UNREACHABLE


async def within_whatsapp_window(
    session: AsyncSession, conversation_id: uuid.UUID, now: datetime
) -> bool:
    """Última mensagem do cliente há menos de 24 h (regra da Cloud API para texto livre).
    Conta do horário informado pela Meta (`external_timestamp`), que é o que a Cloud API usa;
    sem ele, do recebimento."""
    received = func.coalesce(Message.external_timestamp, Message.created_at)
    last = await session.scalar(
        select(func.max(received)).where(
            Message.conversation_id == conversation_id, Message.direction == Direction.INBOUND
        )
    )
    return last is not None and now - last < WHATSAPP_WINDOW


async def pending_visit_for(
    session: AsyncSession, user_id: uuid.UUID, *, is_manager: bool
) -> uuid.UUID | None:
    """Pré-agendamento mais recente que esta pessoa pode confirmar ou recusar pelo WhatsApp:
    o dela (corretor da visita, avisado ou quem assumiu a passagem); gestor, qualquer um."""
    query = (
        select(Booking.id)
        .outerjoin(Handoff, Handoff.id == Booking.handoff_id)
        .join(Resource, Resource.id == Booking.resource_id)
        .outerjoin(TenantMember, TenantMember.id == Resource.member_id)
        .where(Booking.status == agenda_rules.HOLD)
    )
    if not is_manager:
        query = query.where(or_(
            TenantMember.user_id == user_id, Handoff.assigned_to == user_id,
            Handoff.assumed_by == user_id,
        ))  # fmt: skip
    return await session.scalar(query.order_by(Booking.created_at.desc()).limit(1))


async def booking_of_handoff(session: AsyncSession, handoff_id: uuid.UUID) -> uuid.UUID | None:
    return await session.scalar(
        select(Booking.id).where(
            Booking.handoff_id == handoff_id, Booking.status == agenda_rules.HOLD
        ).order_by(Booking.created_at.desc()).limit(1)
    )  # fmt: skip


async def owner_of_handoff_visit(session: AsyncSession, handoff_id: uuid.UUID) -> uuid.UUID | None:
    """Usuário do corretor dono do pré-agendamento da passagem (quem confirma é quem vai)."""
    return await session.scalar(
        select(TenantMember.user_id)
        .join(Resource, Resource.member_id == TenantMember.id)
        .join(Booking, Booking.resource_id == Resource.id)
        .where(Booking.handoff_id == handoff_id, Booking.status == agenda_rules.HOLD)
        .order_by(Booking.created_at.desc()).limit(1)
    )  # fmt: skip


__all__ = [
    "VisitOutcome",
    "VisitService",
    "booking_of_handoff",
    "owner_of_handoff_visit",
    "pending_visit_for",
    "within_whatsapp_window",
]
