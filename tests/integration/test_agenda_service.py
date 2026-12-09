# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Agenda de visitas, serviço (D085, etapa 2): oferta com rodízio, pré-agendamento com travas,
pedidos simultâneos, confirmação, recusa, desmarcação, expiração, bloqueios e isolamento."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.adapters.fake_llm import FakeLLM
from app.core.config import TIMEZONE
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.domain import agenda as rules
from app.models import (
    AppUser,
    AuditLog,
    AvailabilityRule,
    Booking,
    Handoff,
    Resource,
    Tenant,
    TenantMember,
)
from app.models.enums import MemberRole
from app.scheduler.runner import tenants_with_due_holds
from app.workers import agenda
from app.workers.agenda import AgendaError
from tests.factories import create_tenant
from tests.integration.test_panel_operator import Sessions
from tests.integration.test_pipeline import World, keyring, redis, setup_tenant  # noqa: F401

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 14, 8, 0, tzinfo=TIMEZONE)  # segunda, 8h
NINE_TO_SIX = {str(d): [["09:00", "18:00"]] for d in range(7)}


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return NOW.replace(hour=hour, minute=minute) + timedelta(days=day)


async def _broker(app: Sessions, tenant_id: uuid.UUID, name: str) -> uuid.UUID:
    user_id = uuid.uuid4()
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=f"c-{user_id.hex[:10]}@exemplo.com",
                            display_name=name))  # fmt: skip
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=MemberRole.CORRETOR))
    return user_id


async def _agency(
    app: Sessions, ops: Sessions, brokers: int = 2
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    tenant_id = await create_tenant(ops, "Imobiliária Agenda")
    async with ops() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(broker_hours=NINE_TO_SIX)
        )
    users = [await _broker(app, tenant_id, f"Corretor {i}") for i in range(brokers)]
    return tenant_id, users


async def _bookings(app: Sessions, tenant_id: uuid.UUID) -> list[Booking]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(Booking).order_by(Booking.created_at)))


async def _events(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(AuditLog.event_type).order_by(AuditLog.seq)))


async def test_offer_respects_notice_days_and_brokers(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, _ = await _agency(app_sessions, ops_sessions)
    slots = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT02", now=NOW)
    assert [s.start for s in slots] == [at(0, 10, 30), at(1, 9), at(2, 9)]
    async with tenant_session(app_sessions, tenant_id) as session:
        resources = list(await session.scalars(select(Resource)))
    assert len(resources) == 2 and {s.resource_id for s in slots} <= {r.id for r in resources}
    no_brokers = await create_tenant(ops_sessions, "Sem corretor")
    assert await agenda.offer_slots(app_sessions, no_brokers, property_code=None, now=NOW) == []


async def test_hold_then_confirm_with_audit_and_expiry_rule(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, users = await _agency(app_sessions, ops_sessions)
    held = await agenda.hold(
        app_sessions, tenant_id, start=at(1, 9), property_code="LT02", conversation_id=None,
        now=NOW,
    )  # fmt: skip
    assert held is not None and held.end == at(1, 10)
    assert held.expires_at == at(1, 7)  # 24 h passaria de "9h - 2 h" de terça: vale até 7h
    confirmed = await agenda.confirm(app_sessions, tenant_id, held.booking_id, user_id=users[0],
                                     now=NOW + timedelta(hours=1))  # fmt: skip
    assert confirmed.status == "confirmed" and confirmed.confirmed_by == users[0]
    again = await agenda.confirm(app_sessions, tenant_id, held.booking_id, user_id=users[0],
                                 now=NOW + timedelta(hours=2))  # fmt: skip
    assert again.status == "confirmed"  # repetir "1" não muda nada
    assert await _events(app_sessions, tenant_id) == ["booking_held", "booking_confirmed"]
    offered = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT02", now=NOW)
    assert at(1, 9) not in [s.start for s in offered]  # imóvel ocupado para os dois corretores
    other = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT05", now=NOW)
    assert at(1, 9) in [s.start for s in other]  # outro imóvel: o outro corretor está livre


async def test_simultaneous_requests_never_overlap(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """Dez pedidos ao mesmo tempo para o mesmo horário e imóvel: um pré-agendamento só."""
    tenant_id, _ = await _agency(app_sessions, ops_sessions, brokers=3)
    results = await asyncio.gather(*(
        agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code="LT02",
                    conversation_id=None, now=NOW)
        for _ in range(10)
    ))  # fmt: skip
    assert sum(r is not None for r in results) == 1
    assert len(await _bookings(app_sessions, tenant_id)) == 1


async def test_simultaneous_requests_without_property_use_each_free_broker_once(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """Mesmo horário sem imóvel em comum: cada corretor recebe no máximo uma visita."""
    tenant_id, _ = await _agency(app_sessions, ops_sessions, brokers=3)
    results = await asyncio.gather(*(
        agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code=f"C{i}",
                    conversation_id=None, now=NOW)
        for i in range(6)
    ))  # fmt: skip
    held = [r for r in results if r is not None]
    assert len(held) == 3 and len({h.resource_id for h in held}) == 3
    bookings = await _bookings(app_sessions, tenant_id)
    for a in bookings:
        for b in bookings:
            if a.id != b.id and a.resource_id == b.resource_id:
                assert not rules.Interval(a.starts_at, a.ends_at).overlaps(
                    rules.Interval(b.starts_at, b.ends_at)
                )


async def test_decline_cancel_and_expiry_free_the_slot(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, users = await _agency(app_sessions, ops_sessions, brokers=1)
    first = await agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code="LT02",
                              conversation_id=None, now=NOW)  # fmt: skip
    assert first is not None
    assert await agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code="LT02",
                             conversation_id=None, now=NOW) is None  # fmt: skip
    declined = await agenda.cancel(app_sessions, tenant_id, first.booking_id, by=str(users[0]),
                                   now=NOW, user_id=users[0])  # fmt: skip
    assert declined.status == "cancelled" and declined.cancelled_at == NOW
    second = await agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code="LT02",
                               conversation_id=None, now=NOW)  # fmt: skip
    assert second is not None  # recusado libera o horário
    assert await agenda.expire_due(app_sessions, tenant_id, now=NOW) == []
    later = second.expires_at + timedelta(minutes=1)
    assert await agenda.expire_due(app_sessions, tenant_id, now=later) == [second.booking_id]
    with pytest.raises(AgendaError, match="não está mais reservado"):
        await agenda.confirm(app_sessions, tenant_id, second.booking_id, user_id=users[0],
                             now=later)  # fmt: skip
    events = await _events(app_sessions, tenant_id)
    assert events.count("booking_cancelled") == 1 and events.count("booking_expired") == 1


async def test_confirming_a_hold_past_its_expiry_fails_and_records_it(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """Corretor responde "1" depois da validade, antes do job: vira `expired`, não confirma."""
    tenant_id, users = await _agency(app_sessions, ops_sessions, brokers=1)
    held = await agenda.hold(app_sessions, tenant_id, start=at(3, 9), property_code="LT02",
                             conversation_id=None, now=NOW)  # fmt: skip
    assert held is not None
    with pytest.raises(AgendaError, match="venceu"):
        await agenda.confirm(app_sessions, tenant_id, held.booking_id, user_id=users[0],
                             now=held.expires_at + timedelta(seconds=1))  # fmt: skip
    assert (await _bookings(app_sessions, tenant_id))[0].status == "expired"


async def test_broker_and_property_blocks_and_weekly_rules(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, _ = await _agency(app_sessions, ops_sessions, brokers=1)
    await agenda.offer_slots(app_sessions, tenant_id, property_code=None, now=NOW)  # cria o recurso
    async with tenant_session(app_sessions, tenant_id) as session:
        resource = await session.scalar(select(Resource))
        assert resource is not None
        session.add_all([
            AvailabilityRule(tenant_id=tenant_id, kind="block", resource_id=resource.id,
                             starts_at=at(0, 0), ends_at=at(1, 0), note="folga"),
            AvailabilityRule(tenant_id=tenant_id, kind="block", property_code="LT02",
                             starts_at=at(1, 0), ends_at=at(2, 0), note="inquilino no local"),
        ])  # fmt: skip
    slots = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT02", now=NOW)
    assert [s.start for s in slots] == [at(2, 9), at(3, 9), at(4, 9)]
    other = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT05", now=NOW)
    assert other[0].start == at(1, 9)  # o bloqueio do LT02 não vale para outro imóvel
    async with tenant_session(app_sessions, tenant_id) as session:
        weekday = at(2, 0).weekday()
        session.add(AvailabilityRule(tenant_id=tenant_id, kind="weekly", resource_id=resource.id,
                                     weekday=weekday, start_time=at(0, 14).time(),
                                     end_time=at(0, 16).time()))  # fmt: skip
    weekly = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT05", now=NOW)
    # Só quartas, 14h-16h: uma quarta por dia diferente e completa com a primeira quarta.
    assert [s.start for s in weekly] == [at(2, 14), at(2, 14, 30), at(9, 14)]


async def test_removed_broker_stops_getting_visits_and_tenants_are_isolated(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, users = await _agency(app_sessions, ops_sessions, brokers=2)
    other_id, _ = await _agency(app_sessions, ops_sessions, brokers=1)
    held = await agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code=None,
                             conversation_id=None, now=NOW)  # fmt: skip
    assert held is not None
    async with tenant_session(app_sessions, tenant_id) as session:
        resource = await session.get(Resource, held.resource_id)
        assert resource is not None
        await session.execute(delete(TenantMember).where(TenantMember.id == resource.member_id))
    slots = await agenda.offer_slots(app_sessions, tenant_id, property_code=None, now=NOW)
    assert slots and held.resource_id not in {s.resource_id for s in slots}  # saiu da equipe
    assert await _bookings(app_sessions, other_id) == []  # nada vaza para a outra imobiliária
    with pytest.raises(AgendaError):
        await agenda.confirm(app_sessions, other_id, held.booking_id, user_id=users[0], now=NOW)


async def test_scheduler_finds_tenants_with_due_holds(
    app_sessions: Sessions, ops_sessions: Sessions, ops_engine: AsyncEngine
) -> None:
    """O job `pre_agendamentos` só visita imobiliárias com pré-agendamento vencido."""
    tenant_id, _ = await _agency(app_sessions, ops_sessions, brokers=1)
    held = await agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code="LT02",
                             conversation_id=None, now=NOW)  # fmt: skip
    assert held is not None
    async with tenant_session(app_sessions, tenant_id) as session:  # vence "agora" no relógio real
        await session.execute(update(Booking).values(hold_expires_at=datetime.now(TIMEZONE)))
    assert tenant_id in await tenants_with_due_holds(ops_engine)
    await agenda.expire_due(app_sessions, tenant_id, now=datetime.now(TIMEZONE))
    assert tenant_id not in await tenants_with_due_holds(ops_engine)


async def test_pipeline_offers_holds_and_links_the_booking_to_the_handoff(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    """Etapa 3 de ponta a ponta no pipeline real: com a agenda ligada, o pedido de visita
    oferece horários; o número escolhido vira pré-agendamento ligado à passagem `visit`; a
    desmarcação libera. Sem agenda ligada, o pedido segue como passagem."""
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    await _broker(app_sessions, tenant_id, "Corretora Ana")
    world = World(app_sessions, redis, keyring, FakeLLM())
    await world.say(pnid, "Quero agendar uma visita na CASA03")
    async with tenant_session(app_sessions, tenant_id) as session:
        plain = await session.scalar(select(Handoff.reason))
    assert plain == "visit" and await _bookings(app_sessions, tenant_id) == []
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(agenda_config={"enabled": True})
        )
    await world.say(pnid, "Quero agendar uma visita na CASA03")
    offer = world.gateway.sent[-1].body
    assert "Tenho estes horários para visitar" in offer and "1) " in offer
    await world.say(pnid, "1")
    held = world.gateway.sent[-1].body
    assert held.startswith("Pré-agendei sua visita ao CASA03")
    [booking] = await _bookings(app_sessions, tenant_id)
    assert booking.status == "hold" and booking.handoff_id is not None
    assert booking.conversation_id is not None
    await world.say(pnid, "não vou poder ir, pode desmarcar")
    assert world.gateway.sent[-1].body.startswith("Pronto, desmarquei sua visita")
    assert (await _bookings(app_sessions, tenant_id))[0].status == "cancelled"
    assert "booking_cancelled" in await _events(app_sessions, tenant_id)
