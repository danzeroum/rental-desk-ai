"""Agenda de visitas, serviço (D085, etapa 2): oferecer, segurar, confirmar, recusar, desmarcar
e expirar. Tudo sob RLS (`tenant_session`); cada mudança vai para a trilha imutável, sem dado
pessoal do cliente.

**Concorrência (sem `btree_gist`):** `hold` faz numa transação só:
1. trava consultiva do imóvel (`pg_advisory_xact_lock`), primeiro, para todos os pedidos do mesmo
   imóvel passarem em fila;
2. trava das linhas dos corretores candidatos, todas de uma vez e em ordem de id (dois pedidos
   travam na mesma ordem: sem deadlock);
3. relê o ocupado já com as travas e grava no primeiro candidato livre, na ordem do rodízio.

Quem chega depois vê o agendamento do outro e cai no próximo corretor livre ou recebe `None`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.config import TIMEZONE
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import agenda, visit_chat
from app.domain.agenda import BookingData, Interval, Settings, Slot
from app.domain.hours import BusinessHours, InvalidHoursError
from app.models import AppUser, AvailabilityRule, Booking, Resource, Tenant, TenantMember
from app.models.enums import MemberRole
from app.workers.calendar_sync import CalendarSync

log = get_logger(__name__)


class AgendaError(Exception):
    """Mensagem para quem pediu (corretor no painel ou no WhatsApp)."""


# --- Recursos ------------------------------------------------------------------------------


async def sync_resources(session: AsyncSession, tenant_id: uuid.UUID) -> list[Resource]:
    """Um recurso por corretor ativo da imobiliária; quem saiu da equipe fica inativo (o
    histórico de agendamentos continua apontando para ele)."""
    members = (await session.execute(
        select(TenantMember.id, AppUser.display_name)
        .join(AppUser, AppUser.id == TenantMember.user_id)
        .where(TenantMember.role == MemberRole.CORRETOR, AppUser.is_active.is_(True))
    )).all()  # fmt: skip
    for member_id, name in members:
        # Pedidos simultâneos podem criar o mesmo recurso: o segundo não faz nada.
        await session.execute(
            insert(Resource)
            .values(tenant_id=tenant_id, member_id=member_id, name=name)
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "member_id"],
                index_where=Resource.member_id.is_not(None),
            )
        )
    names = dict(members)
    for resource in await session.scalars(select(Resource).where(Resource.kind == "broker")):
        if resource.member_id in names:
            if not resource.active or resource.name != names[resource.member_id]:
                resource.active, resource.name = True, names[resource.member_id]
        elif resource.active:
            resource.active = False
    await session.flush()
    rows = await session.scalars(
        select(Resource).where(Resource.active.is_(True)).order_by(Resource.created_at, Resource.id)
    )
    return list(rows)


async def _grade(session: AsyncSession, tenant: Tenant, resource: Resource) -> BusinessHours:
    """Turnos `weekly` do recurso; senão a escala de plantão; senão o horário da imobiliária."""
    weekly = list(await session.scalars(
        select(AvailabilityRule).where(
            AvailabilityRule.resource_id == resource.id, AvailabilityRule.kind == "weekly"
        )
    ))  # fmt: skip
    if weekly:
        raw: dict[str, list[list[str]]] = {}
        for rule in weekly:
            if rule.weekday is None or rule.start_time is None or rule.end_time is None:
                continue  # pragma: no cover - CHECK do banco garante os campos
            raw.setdefault(str(rule.weekday), []).append(
                [rule.start_time.strftime("%H:%M"), rule.end_time.strftime("%H:%M")]
            )
        return BusinessHours.from_json(raw)
    duty = await session.scalar(
        select(TenantMember.duty_hours).where(TenantMember.id == resource.member_id)
    )
    for source in (duty, tenant.broker_hours):
        if source:
            try:
                return BusinessHours.from_json(source)
            except InvalidHoursError:
                log.warning("grade_da_agenda_invalida")
    return BusinessHours.from_json(None)


# --- Ocupado ---------------------------------------------------------------------------------


async def _busy(
    session: AsyncSession,
    resource_ids: Sequence[uuid.UUID],
    property_code: str | None,
    window: Interval,
    now: datetime,
    *,
    external: Mapping[uuid.UUID, list[Interval]] | None = None,
) -> dict[uuid.UUID, list[Interval]]:
    """Ocupado de cada recurso dentro da janela: bloqueios e agendamentos dele, mais os do
    imóvel (bloqueio do imóvel e visita de qualquer corretor ao mesmo imóvel) e o ocupado da
    agenda externa dele (Google Agenda, D089), lido antes da transação."""
    rule_owner: list[ColumnElement[bool]] = [AvailabilityRule.resource_id.in_(resource_ids)]
    booking_owner: list[ColumnElement[bool]] = [Booking.resource_id.in_(resource_ids)]
    if property_code:
        rule_owner.append(AvailabilityRule.property_code == property_code)
        booking_owner.append(Booking.property_code == property_code)
    rules = list(await session.scalars(
        select(AvailabilityRule).where(
            AvailabilityRule.kind == "block",
            AvailabilityRule.starts_at < window.end, AvailabilityRule.ends_at > window.start,
            or_(*rule_owner),
        )
    ))  # fmt: skip
    bookings = list(await session.scalars(
        select(Booking).where(
            Booking.status.in_(agenda.ACTIVE_STATUSES),
            Booking.starts_at < window.end, Booking.ends_at > window.start,
            or_(*booking_owner),
        )
    ))  # fmt: skip
    shared_blocks = [
        Interval(r.starts_at, r.ends_at) for r in rules
        if r.resource_id is None and r.starts_at and r.ends_at
    ]  # fmt: skip
    shared = [b for b in bookings if property_code and b.property_code == property_code]
    busy: dict[uuid.UUID, list[Interval]] = {}
    for rid in resource_ids:
        own_blocks = [Interval(r.starts_at, r.ends_at) for r in rules
                      if r.resource_id == rid and r.starts_at and r.ends_at]  # fmt: skip
        own_blocks += (external or {}).get(rid, [])
        own = [b for b in bookings if b.resource_id == rid]
        data = [BookingData(b.starts_at, b.ends_at, b.status, b.hold_expires_at, b.property_code)
                for b in {*own, *shared}]  # fmt: skip
        busy[rid] = agenda.busy_intervals(data, [*own_blocks, *shared_blocks], now=now)
    return busy


async def _rotation(session: AsyncSession, resources: Sequence[Resource]) -> list[Resource]:
    """Ordem de rodízio: quem recebeu visita há mais tempo (ou nunca) primeiro; empate pela
    ordem de cadastro. Mesmo critério das passagens (RF29)."""
    last = dict((await session.execute(
        select(Booking.resource_id, func.max(Booking.created_at)).group_by(Booking.resource_id)
    )).all())  # fmt: skip
    position = {r.id: i for i, r in enumerate(resources)}

    def key(resource: Resource) -> tuple[bool, float, int]:
        at = last.get(resource.id)
        return (at is not None, at.timestamp() if at else 0.0, position[resource.id])

    return sorted(resources, key=key)


# --- Oferta ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Context:
    tenant: Tenant
    settings: Settings
    resources: list[Resource]


async def _context(session: AsyncSession, tenant_id: uuid.UUID) -> _Context:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise AgendaError("imobiliária não encontrada")
    resources = await sync_resources(session, tenant_id)
    return _Context(tenant, Settings.from_json(tenant.agenda_config), resources)


async def _free_by_resource(
    session: AsyncSession, ctx: _Context, resources: Sequence[Resource],
    property_code: str | None, now: datetime, *,
    external: Mapping[uuid.UUID, list[Interval]] | None = None,
) -> dict[uuid.UUID, list[Slot]]:  # fmt: skip
    settings = ctx.settings
    horizon = _horizon(settings, now)
    busy = await _busy(
        session, [r.id for r in resources], property_code, horizon, now, external=external
    )
    today = now.astimezone(TIMEZONE).date()
    free: dict[uuid.UUID, list[Slot]] = {}
    for resource in resources:
        grade = await _grade(session, ctx.tenant, resource)
        windows = agenda.weekly_windows(grade, today, settings.horizon_days + 1)
        free[resource.id] = agenda.free_slots(
            windows, busy[resource.id], now=now, settings=settings, resource_id=resource.id
        )
    return free


def _horizon(settings: Settings, now: datetime) -> Interval:
    return Interval(now, now + timedelta(days=settings.horizon_days + 1))


async def external_busy(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    calendars: CalendarSync | None,
    now: datetime,
) -> dict[uuid.UUID, list[Interval]]:
    """Ocupado da agenda externa dos corretores (D089), lido fora de qualquer trava: a espera
    do Google nunca segura linhas da agenda. Sem conexão ou com falha: vazio (só a interna)."""
    if calendars is None or not calendars.available:
        return {}
    async with tenant_session(sessions, tenant_id) as session:
        ctx = await _context(session, tenant_id)
        ids = [r.id for r in ctx.resources]
        window = _horizon(ctx.settings, now)
    return await calendars.busy(tenant_id, ids, window)


def _merge(free: dict[uuid.UUID, list[Slot]], order: Sequence[Resource]) -> list[Slot]:
    """Um horário por início, atribuído ao primeiro corretor livre na ordem do rodízio."""
    by_start: dict[datetime, Slot] = {}
    for resource in order:
        for slot in free.get(resource.id, []):
            by_start.setdefault(slot.start, slot)
    return sorted(by_start.values())


async def offer_slots(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    *,
    property_code: str | None,
    now: datetime,
    count: int = agenda.OFFER_COUNT,
    calendars: CalendarSync | None = None,
    exclude: Iterable[datetime] = (),
) -> list[Slot]:
    """Poucos horários livres (dias diferentes primeiro), já com o corretor do rodízio.
    `exclude`: inícios que não voltam à oferta (o horário que o corretor acabou de recusar)."""
    external = await external_busy(sessions, tenant_id, calendars, now)
    skip = set(exclude)
    async with tenant_session(sessions, tenant_id) as session:
        ctx = await _context(session, tenant_id)
        if not ctx.resources:
            return []
        order = await _rotation(session, ctx.resources)
        free = await _free_by_resource(session, ctx, order, property_code, now, external=external)
        if skip:
            free = {rid: [s for s in slots if s.start not in skip] for rid, slots in free.items()}
    return agenda.offer(_merge(free, order), count)


# --- Pré-agendamento ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Held:
    booking_id: uuid.UUID
    resource_id: uuid.UUID
    start: datetime
    end: datetime
    expires_at: datetime


async def _lock_property(session: AsyncSession, tenant_id: uuid.UUID, code: str | None) -> None:
    if code:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"agenda:{tenant_id}:{code}"},
        )


async def hold(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    *,
    start: datetime,
    property_code: str | None,
    conversation_id: uuid.UUID | None,
    now: datetime,
    handoff_id: uuid.UUID | None = None,
    calendars: CalendarSync | None = None,
) -> Held | None:
    """Segura o horário para o primeiro corretor livre. `None` se ninguém está livre nele (foi
    ocupado depois da oferta, ou não é um horário oferecível). O ocupado do Google é relido
    antes das travas: um compromisso marcado depois da oferta também tira o corretor."""
    external = await external_busy(sessions, tenant_id, calendars, now)
    async with tenant_session(sessions, tenant_id) as session:
        ctx = await _context(session, tenant_id)
        await _lock_property(session, tenant_id, property_code)
        ids = sorted(r.id for r in ctx.resources)
        if not ids:
            return None
        locked = list(await session.scalars(
            select(Resource).where(Resource.id.in_(ids)).order_by(Resource.id).with_for_update()
        ))  # fmt: skip
        order = await _rotation(session, [r for r in ctx.resources if r in locked])
        free = await _free_by_resource(session, ctx, order, property_code, now, external=external)
        chosen = next((r for r in order if any(s.start == start for s in free.get(r.id, []))), None)
        if chosen is None:
            log.info("pre_agendamento_sem_corretor_livre")
            return None
        end = start + ctx.settings.duration
        expires = agenda.hold_expiry(start, now=now, settings=ctx.settings)
        booking = Booking(
            tenant_id=tenant_id, resource_id=chosen.id, property_code=property_code,
            conversation_id=conversation_id, handoff_id=handoff_id, starts_at=start,
            ends_at=end, status=agenda.HOLD, hold_expires_at=expires,
        )  # fmt: skip
        session.add(booking)
        await session.flush()
        await _audit(session, tenant_id, booking, "booking_held", by="cliente")
        held = Held(booking.id, chosen.id, start, end, expires)
    log.info("pre_agendamento_feito")
    return held


async def _audit(
    session: AsyncSession, tenant_id: uuid.UUID, booking: Booking, event: str, **extra: Any
) -> None:
    await append_audit(
        session, tenant_id=tenant_id, conversation_id=booking.conversation_id, event_type=event,
        payload={"booking_id": str(booking.id), "property_code": booking.property_code,
                 "starts_at": booking.starts_at.isoformat(), **extra},
    )  # fmt: skip


# --- Corretor e cliente ------------------------------------------------------------------------


async def _locked_booking(session: AsyncSession, booking_id: uuid.UUID) -> Booking:
    booking = await session.get(Booking, booking_id, with_for_update=True)
    if booking is None:
        raise AgendaError("agendamento não encontrado")
    return booking


async def confirm(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    now: datetime,
) -> Booking:
    """Corretor aprova o pré-agendamento ("1" no WhatsApp ou o painel). Repetir não muda nada."""
    booking, _ = await confirm_changed(sessions, tenant_id, booking_id, user_id=user_id, now=now)
    return booking


async def confirm_changed(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    now: datetime,
) -> tuple[Booking, bool]:
    """Como `confirm`, dizendo se esta chamada confirmou (`False` = já estava confirmada)."""
    expired = False
    async with tenant_session(sessions, tenant_id, user_id=user_id) as session:
        booking = await _locked_booking(session, booking_id)
        if booking.status == agenda.CONFIRMED:
            return booking, False
        if booking.status != agenda.HOLD:
            raise AgendaError("esse horário não está mais reservado; ofereça outro ao cliente")
        if booking.hold_expires_at is not None and booking.hold_expires_at <= now:
            # Grava a expiração antes de avisar (o erro dentro da transação a desfaria).
            booking.status, booking.hold_expires_at, expired = agenda.EXPIRED, None, True
            await _audit(session, tenant_id, booking, "booking_expired", by="sistema")
        else:
            await _take_over(session, booking, user_id, now)
            booking.status, booking.confirmed_at = agenda.CONFIRMED, now
            booking.confirmed_by, booking.hold_expires_at = user_id, None
            await _audit(session, tenant_id, booking, "booking_confirmed", by=str(user_id))
    if expired:
        raise AgendaError("o pré-agendamento venceu; ofereça outro horário ao cliente")
    log.info("visita_confirmada")
    return booking, True


async def _take_over(
    session: AsyncSession, booking: Booking, user_id: uuid.UUID, now: datetime
) -> None:
    """Quem confirma é quem vai (D085): corretor que confirma visita pré-agendada para outro
    passa a ser o dono dela, se estiver livre no horário. Gestor sem agenda confirma em nome do
    corretor da visita, sem mudar o dono."""
    mine = await session.scalar(
        select(Resource).join(TenantMember, TenantMember.id == Resource.member_id)
        .where(TenantMember.user_id == user_id, Resource.active.is_(True))
        .with_for_update()
    )  # fmt: skip
    if mine is None or mine.id == booking.resource_id:
        return
    window = Interval(booking.starts_at, booking.ends_at)
    busy = await _busy(session, [mine.id], None, window, now)
    if any(b.overlaps(window) for b in busy[mine.id]):
        raise AgendaError(
            "você tem outro compromisso nesse horário; recuse para o cliente receber outra opção"
        )
    booking.resource_id = mine.id


async def decline(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    now: datetime,
) -> tuple[Booking, int]:
    """Corretor recusa o horário (D089): o pré-agendamento ou a visita é cancelada e libera a
    agenda. Devolve o agendamento e quantas recusas a passagem já teve (inclui esta)."""
    async with tenant_session(sessions, tenant_id, user_id=user_id) as session:
        booking = await _locked_booking(session, booking_id)
        if booking.status not in agenda.ACTIVE_STATUSES:
            raise AgendaError("esse horário já não está reservado")
        booking.status, booking.cancelled_at, booking.hold_expires_at = (
            agenda.CANCELLED, now, None,
        )  # fmt: skip
        booking.declined_by = user_id
        await _audit(session, tenant_id, booking, "booking_cancelled", by=str(user_id),
                     motivo="recusa_do_corretor")  # fmt: skip
        await session.flush()
        declines = await declines_for(session, booking)
    log.info("horario_recusado_pelo_corretor")
    return booking, declines


async def declines_for(session: AsyncSession, booking: Booking) -> int:
    """Recusas da mesma passagem (ou da mesma conversa, sem passagem)."""
    if booking.handoff_id is not None:
        owner: ColumnElement[bool] = Booking.handoff_id == booking.handoff_id
    elif booking.conversation_id is not None:
        owner = Booking.conversation_id == booking.conversation_id
    else:
        return 1
    count = await session.scalar(
        select(func.count()).select_from(Booking).where(owner, Booking.declined_by.is_not(None))
    )
    return int(count or 0)


async def cancel(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    *,
    by: str,
    now: datetime,
    user_id: uuid.UUID | None = None,
) -> Booking:
    """Corretor recusa o horário (`by` = id dele) ou cliente desmarca (`by` = "cliente")."""
    async with tenant_session(sessions, tenant_id, user_id=user_id) as session:
        booking = await _locked_booking(session, booking_id)
        if booking.status not in agenda.ACTIVE_STATUSES:
            return booking
        booking.status, booking.cancelled_at, booking.hold_expires_at = (
            agenda.CANCELLED, now, None,
        )  # fmt: skip
        await _audit(session, tenant_id, booking, "booking_cancelled", by=by)
    return booking


async def expire_due(
    sessions: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, *, now: datetime
) -> list[uuid.UUID]:
    """Pré-agendamentos vencidos viram `expired` (job do scheduler). Devolve os ids."""
    async with tenant_session(sessions, tenant_id) as session:
        due = list(await session.scalars(
            select(Booking).where(Booking.status == agenda.HOLD, Booking.hold_expires_at <= now)
            .with_for_update(skip_locked=True)
        ))  # fmt: skip
        for booking in due:
            booking.status, booking.hold_expires_at = agenda.EXPIRED, None
            await _audit(session, tenant_id, booking, "booking_expired", by="sistema")
    if due:
        log.info("pre_agendamentos_vencidos", quantidade=len(due))
    return [b.id for b in due]


async def link_handoff(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    handoff_id: uuid.UUID,
) -> None:
    """Liga o pré-agendamento à passagem aberta para o corretor confirmar."""
    async with tenant_session(sessions, tenant_id) as session:
        await session.execute(
            update(Booking).where(Booking.id == booking_id).values(handoff_id=handoff_id)
        )


def visible(bookings: Iterable[Booking]) -> list[Booking]:
    """Agendamentos que ainda importam para a agenda (pré-agendados e confirmados)."""
    return [b for b in bookings if b.status in agenda.ACTIVE_STATUSES]


@dataclass(frozen=True)
class ServiceAgenda:
    """A agenda que o motor usa em produção (`visit_chat.VisitAgenda`), presa a uma
    imobiliária, a uma conversa e ao relógio da volta."""

    sessions: async_sessionmaker[AsyncSession]
    tenant_id: uuid.UUID
    conversation_id: uuid.UUID
    now: datetime
    calendars: CalendarSync | None = None

    async def offer(self, property_code: str | None, after: datetime | None = None) -> list[Slot]:
        if after is None:
            return await offer_slots(
                self.sessions, self.tenant_id, property_code=property_code, now=self.now,
                calendars=self.calendars,
            )  # fmt: skip
        later = await offer_slots(
            self.sessions, self.tenant_id, property_code=property_code, now=self.now, count=50,
            calendars=self.calendars,
        )  # fmt: skip
        return agenda.offer([s for s in later if s.start > after])

    async def hold(self, start: datetime, property_code: str | None) -> visit_chat.Held | None:
        held = await hold(
            self.sessions, self.tenant_id, start=start, property_code=property_code,
            conversation_id=self.conversation_id, now=self.now, calendars=self.calendars,
        )  # fmt: skip
        if held is None:
            return None
        return visit_chat.Held(held.booking_id, held.start, held.end, held.expires_at)

    async def cancel(self, booking_id: uuid.UUID) -> bool:
        try:
            booking = await cancel(
                self.sessions, self.tenant_id, booking_id, by="cliente", now=self.now
            )
        except AgendaError:
            return False
        return (
            booking.status == agenda.CANCELLED and booking.conversation_id == self.conversation_id
        )


def enabled(config: dict[str, Any] | None) -> bool:
    """Agenda ligada na imobiliária (`tenant.agenda_config.enabled`). Desligada por padrão: quem
    já atende continua com a passagem de sempre até o gestor ligar (etapa 4, painel)."""
    return bool((config or {}).get("enabled"))
