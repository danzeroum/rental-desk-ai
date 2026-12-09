# ruff: noqa: F811 - as fixtures `world`, `redis` e `keyring` vêm de test_handoffs/test_pipeline
"""Agenda, etapa 4 (D085) e agenda externa (D089), de ponta a ponta com banco real:

(a) ocupado combinado: agenda interna + free/busy do Google do corretor, na oferta e no hold;
(b) "1" no WhatsApp confirma, cria o evento no Google (sem dado do cliente) e avisa o cliente;
(c) "2" recusa: nova oferta sem o horário recusado, novo pré-agendamento avisa o corretor dono e,
    passado o limite, a equipe combina (cliente e gestor avisados);
(d) Google fora do ar, lento ou com token recusado: vale a agenda interna, sem travar nada;
    janela de 24 h do WhatsApp: fora dela, nada de texto livre ao cliente.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.adapters.google_calendar import FakeGoogleCalendar
from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.domain.agenda import Interval
from app.domain.calendar_sync import (
    CalendarAuthError,
    CalendarStatus,
    CalendarUnavailableError,
    VisitEvent,
)
from app.models import (
    AuditLog,
    AvailabilityRule,
    Booking,
    CalendarConnection,
    Conversation,
    Resource,
    Tenant,
    TenantMember,
)
from app.models.agenda import EXPIRED_CONNECTION
from app.workers import agenda
from app.workers.calendar_sync import CalendarConnectError, CalendarSync
from app.workers.visits import VisitService
from tests.integration.test_agenda_service import NOW, _agency, at
from tests.integration.test_handoffs import ANA, BIA, GESTORA, GUEST, World, team, world  # noqa: F401
from tests.integration.test_panel_operator import Sessions
from tests.integration.test_pipeline import keyring, redis  # noqa: F401

pytestmark = pytest.mark.integration
CALLBACK = "https://app/painel/agenda/google/retorno"


async def _resource_of(app: Sessions, tenant_id: uuid.UUID, name: str | None) -> uuid.UUID:
    """Recurso do corretor `name` (ou o único, com `None`): a ordem dos recursos criados na
    mesma transação não é fixa."""
    async with tenant_session(app, tenant_id) as session:
        resources = await agenda.sync_resources(session, tenant_id)
    if name is None:
        [resource] = resources
        return resource.id
    return next(r.id for r in resources if r.name == name)


async def _connect(
    sync: CalendarSync, app: Sessions, tenant_id: uuid.UUID, code: str, name: str | None = None
) -> uuid.UUID:
    resource_id = await _resource_of(app, tenant_id, name)
    async with tenant_session(app, tenant_id) as session:
        resource = await session.get(Resource, resource_id)
    assert resource is not None
    user_id = await _user_of(app, tenant_id, resource)
    await sync.connect(tenant_id, resource_id, code=code, redirect_uri=CALLBACK, user_id=user_id)
    return resource_id


async def _events(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(AuditLog.event_type).order_by(AuditLog.seq)))


async def _bookings(app: Sessions, tenant_id: uuid.UUID) -> list[Booking]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(Booking).order_by(Booking.created_at)))


def _sync(app: Sessions, keyring: Keyring, google: FakeGoogleCalendar, **kw: float) -> CalendarSync:
    return CalendarSync(sessions=app, keyring=keyring, api=google, clock=lambda: NOW, **kw)


# --- (a) ocupado combinado -----------------------------------------------------------------------


async def test_offer_and_hold_combine_internal_agenda_with_google_free_busy(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await _agency(app_sessions, ops_sessions, brokers=1)
    google = FakeGoogleCalendar()
    sync = _sync(app_sessions, keyring, google)
    internal = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT02", now=NOW)
    assert [s.start for s in internal] == [at(0, 10, 30), at(1, 9), at(2, 9)]

    await _connect(sync, app_sessions, tenant_id, "ana")
    # Compromisso pessoal na terça das 8h às 11h e bloqueio interno na quarta de manhã.
    google.busy_by_token["access-ana"] = [Interval(at(1, 8), at(1, 11))]
    async with tenant_session(app_sessions, tenant_id) as session:
        resource = (await agenda.sync_resources(session, tenant_id))[0]
        session.add(AvailabilityRule(tenant_id=tenant_id, kind="block", resource_id=resource.id,
                                     starts_at=at(2, 9), ends_at=at(2, 12)))  # fmt: skip
    combined = await agenda.offer_slots(
        app_sessions, tenant_id, property_code="LT02", now=NOW, calendars=sync
    )
    assert [s.start for s in combined] == [at(0, 10, 30), at(1, 11), at(2, 12)]
    assert "free_busy" in google.calls

    # Compromisso marcado no Google depois da oferta: o hold relê e recusa o horário.
    google.busy_by_token["access-ana"].append(Interval(at(1, 11), at(1, 12)))
    lost = await agenda.hold(app_sessions, tenant_id, start=at(1, 11), property_code="LT02",
                             conversation_id=None, now=NOW, calendars=sync)  # fmt: skip
    assert lost is None
    kept = await agenda.hold(app_sessions, tenant_id, start=at(0, 10, 30), property_code="LT02",
                             conversation_id=None, now=NOW, calendars=sync)  # fmt: skip
    assert kept is not None

    # Token guardado cifrado, preso à imobiliária e ao corretor; nunca em texto.
    async with tenant_session(app_sessions, tenant_id) as session:
        conn = await session.scalar(select(CalendarConnection))
    assert conn is not None and b"access-ana" not in conn.access_token_enc
    assert conn.refresh_token_enc is not None and b"refresh-ana" not in conn.refresh_token_enc
    assert [s.status for s in await sync.statuses(tenant_id)] == [CalendarStatus.CONNECTED]
    assert "calendar_connected" in await _events(app_sessions, tenant_id)


async def test_connect_refuses_missing_scopes_and_disconnect_revokes(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, users = await _agency(app_sessions, ops_sessions, brokers=1)
    google = FakeGoogleCalendar(granted=("https://www.googleapis.com/auth/calendar.events",))
    sync = _sync(app_sessions, keyring, google)
    with pytest.raises(CalendarConnectError, match="faltou permitir"):
        await _connect(sync, app_sessions, tenant_id, "ana")
    google.granted = FakeGoogleCalendar().granted
    resource_id = await _connect(sync, app_sessions, tenant_id, "ana")
    assert await sync.disconnect(tenant_id, resource_id, user_id=users[0])
    assert google.revoked == ["refresh-ana"]
    assert [s.status for s in await sync.statuses(tenant_id)] == [CalendarStatus.INTERNAL]
    assert "calendar_disconnected" in await _events(app_sessions, tenant_id)


# --- (d) falhas do Google: vale a agenda interna -------------------------------------------------


class SlowGoogle(FakeGoogleCalendar):
    async def free_busy(
        self, access_token: str, calendar_id: str, window: Interval
    ) -> list[Interval]:
        await asyncio.sleep(1)
        return []


async def test_google_outage_timeout_and_revoked_token_fall_back_to_internal_agenda(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, users = await _agency(app_sessions, ops_sessions, brokers=1)
    google = FakeGoogleCalendar()
    sync = _sync(app_sessions, keyring, google)
    resource_id = await _connect(sync, app_sessions, tenant_id, "ana")
    internal = [s.start for s in await agenda.offer_slots(
        app_sessions, tenant_id, property_code="LT02", now=NOW
    )]  # fmt: skip

    google.fail_with = CalendarUnavailableError("Google respondeu 503")
    down = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT02", now=NOW,
                                    calendars=sync)  # fmt: skip
    assert [s.start for s in down] == internal  # oferta segue, só com a agenda interna
    async with tenant_session(app_sessions, tenant_id) as session:
        conn = await session.scalar(select(CalendarConnection))
    assert conn is not None and conn.status == "connected" and conn.last_error_at == NOW

    slow = _sync(app_sessions, keyring, SlowGoogle(), timeout=0.05)
    late = await agenda.offer_slots(app_sessions, tenant_id, property_code="LT02", now=NOW,
                                    calendars=slow)  # fmt: skip
    assert [s.start for s in late] == internal

    google.fail_with = CalendarAuthError("Google recusou a credencial (401)")
    held = await agenda.hold(app_sessions, tenant_id, start=internal[0], property_code="LT02",
                             conversation_id=None, now=NOW, calendars=sync)  # fmt: skip
    assert held is not None  # token recusado não trava o pré-agendamento
    async with tenant_session(app_sessions, tenant_id) as session:
        conn = await session.scalar(select(CalendarConnection))
    assert conn is not None and conn.status == EXPIRED_CONNECTION
    assert [s.status for s in await sync.statuses(tenant_id)] == [CalendarStatus.EXPIRED]
    assert "calendar_token_expired" in await _events(app_sessions, tenant_id)

    # Com o token vencido, o Google nem é chamado; a confirmação vale e o evento fica de fora.
    google.fail_with, google.calls = None, []
    gateway = FakeWhatsAppGateway()
    visits = VisitService(
        sessions=app_sessions, gateway=gateway, keyring=keyring, calendars=sync,
        public_base_url="https://app", clock=lambda: NOW,
    )  # fmt: skip
    outcome = await visits.confirm(tenant_id, held.booking_id, users[0], via="panel")
    assert outcome.google is False and google.calls == [] and google.events == {}
    assert gateway.sent == [] and gateway.templates == []  # visita sem conversa: nada sai
    [booking] = await _bookings(app_sessions, tenant_id)
    assert booking.status == "confirmed" and booking.external_event_id is None
    assert resource_id == booking.resource_id


# --- (b) e (c) pelo WhatsApp, com o pipeline real ----------------------------------------------


async def _agenda_on(world: World, **config: int) -> FakeGoogleCalendar:
    google = FakeGoogleCalendar()
    sync = CalendarSync(sessions=world.app, keyring=world.service.keyring, api=google,
                        clock=world.clock)  # fmt: skip
    world.service.visits = VisitService(
        sessions=world.app, gateway=world.gateway, keyring=world.service.keyring, calendars=sync,
        public_base_url="https://app", clock=world.clock,
    )  # fmt: skip
    async with tenant_session(world.app, world.tenant) as session:
        await session.execute(update(Tenant).where(Tenant.id == world.tenant)
                              .values(agenda_config={"enabled": True, **config}))  # fmt: skip
        # Recursos criados na mesma transação empatam em `created_at`: fixa a ordem de cadastro
        # (Ana, Bia, Caio) para o rodízio ser previsível.
        for position, resource in enumerate(
            sorted(await agenda.sync_resources(session, world.tenant), key=lambda r: r.name)
        ):
            resource.created_at = world.clock.now - timedelta(days=30 - position)
    return google


def _texts_to(world: World, phone: str) -> list[str]:
    return [m.body for m in world.gateway.texts if m.to == phone.removeprefix("+")]


async def _guest_state(world: World) -> dict[str, object]:
    async with tenant_session(world.app, world.tenant) as session:
        conversation = await session.scalar(
            select(Conversation).join(Booking, Booking.conversation_id == Conversation.id)
        )
    assert conversation is not None
    return conversation.state_json


async def test_broker_1_confirms_visit_creates_google_event_and_tells_the_client(
    world: World,
) -> None:
    ids = await team(world)
    google = await _agenda_on(world)
    assert world.service.visits is not None and world.service.visits.calendars is not None
    await _connect(world.service.visits.calendars, world.app, world.tenant, "ana", "Ana")
    await world.say("Quero agendar uma visita na CASA03")
    assert "Tenho estes horários para visitar" in world.gateway.sent[-1].body
    await world.say("1")
    [hold] = await _bookings(world.app, world.tenant)
    assert hold.status == "hold" and hold.handoff_id is not None
    # Quem confirma é quem vai: o aviso da passagem vai ao corretor dono do pré-agendamento,
    # com o horário e o "2" no resumo.
    [notice] = [m for m in world.gateway.templates if m.to == ANA.removeprefix("+")]
    assert "visita pré-agendada" in notice.params[3] and "2 recusa o horário" in notice.params[3]

    await world.say("1", sender=ANA.removeprefix("+"))
    [booking] = await _bookings(world.app, world.tenant)
    assert booking.status == "confirmed" and booking.confirmed_by == ids["ana"]
    assert booking.external_event_id is not None
    [event] = google.events.values()
    assert isinstance(event, VisitEvent) and event.title.startswith("Visita CASA03")
    assert (event.start, event.end) == (booking.starts_at, booking.ends_at)
    assert GUEST not in event.description and "Ana" not in event.description  # sem dado do cliente
    assert "https://app/painel/passagens#passagem-" in event.description
    assert _texts_to(world, f"+{GUEST}")[-1].startswith("Sua visita ao CASA03 está confirmada para")
    reply = _texts_to(world, ANA)[-1]
    assert "Você assumiu a conversa" in reply and "já está no seu Google Agenda" in reply
    assert "O cliente recebeu a confirmação." in reply
    events = await _events(world.app, world.tenant)
    assert {"booking_confirmed", "calendar_event_created", "visit_confirmed_sent"} <= set(events)

    # Repetir "1" não duplica evento nem mensagem ao cliente.
    sent = len(_texts_to(world, f"+{GUEST}"))
    await world.say("1", sender=ANA.removeprefix("+"))
    assert len(google.events) == 1 and len(_texts_to(world, f"+{GUEST}")) == sent


async def test_broker_2_declines_reoffers_without_that_slot_and_stops_at_the_limit(
    world: World,
) -> None:
    ids = await team(world)
    await _agenda_on(world, max_reoffers=1)
    await world.say("Quero agendar uma visita na CASA03")
    await world.say("1")
    [first] = await _bookings(world.app, world.tenant)

    await world.say("2", sender=ANA.removeprefix("+"))
    [declined] = await _bookings(world.app, world.tenant)
    assert declined.status == "cancelled" and declined.declined_by == ids["ana"]
    reoffer = _texts_to(world, f"+{GUEST}")[-1]
    assert reoffer.startswith("O corretor não pode nesse horário. Tenho estes horários")
    state = await _guest_state(world)
    offered = state["offered_slots"]
    assert isinstance(offered, list) and offered and state["booking_id"] is None
    assert first.starts_at.isoformat() not in [str(s) for s in offered]
    assert "O cliente recebeu novas opções de horário." in _texts_to(world, ANA)[-1]

    # O cliente escolhe de novo: novo pré-agendamento na mesma passagem; o dono é avisado.
    before = len(world.gateway.templates)
    await world.say("1")
    bookings = await _bookings(world.app, world.tenant)
    assert [b.status for b in bookings] == ["cancelled", "hold"]
    second = bookings[1]
    assert second.handoff_id == first.handoff_id and second.starts_at != first.starts_at
    owner_phone = BIA  # o rodízio da agenda passa ao corretor sem visita
    assert any(m.to == owner_phone.removeprefix("+") for m in world.gateway.templates[before:])

    # Segunda recusa passa o limite (1): a equipe combina; cliente e gestora avisados.
    await world.say("2", sender=owner_phone.removeprefix("+"))
    assert _texts_to(world, f"+{GUEST}")[-1].startswith("O corretor não pode nesse horário. Uma")
    assert "Limite de novas ofertas atingido" in _texts_to(world, owner_phone)[-1]
    assert any(m.to == GESTORA.removeprefix("+") and "recusou 2 horário" in m.body
               for m in world.gateway.templates)  # fmt: skip
    assert "visit_reoffer_stopped" in await _events(world.app, world.tenant)
    await world.say("2", sender=ANA.removeprefix("+"))
    assert "Não encontrei visita pré-agendada" in _texts_to(world, ANA)[-1]


async def test_outside_whatsapp_window_the_client_gets_no_free_text(world: World) -> None:
    await team(world)
    await _agenda_on(world, hold_minutes=4 * 24 * 60)
    await world.say("Quero agendar uma visita na CASA03")
    await world.say("3")  # o horário mais distante: o pré-agendamento ainda vale amanhã
    sent = len(_texts_to(world, f"+{GUEST}"))
    world.advance(25 * 60)
    await world.say("1", sender=ANA.removeprefix("+"))
    [booking] = await _bookings(world.app, world.tenant)
    assert booking.status == "confirmed"
    assert len(_texts_to(world, f"+{GUEST}")) == sent  # nada ao cliente fora da janela
    assert "não pôde ser avisado" in _texts_to(world, ANA)[-1]
    assert "visit_client_not_notified" in await _events(world.app, world.tenant)


async def test_confirming_someone_elses_visit_moves_it_to_the_broker_when_free(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, users = await _agency(app_sessions, ops_sessions, brokers=2)
    held = await agenda.hold(app_sessions, tenant_id, start=at(1, 9), property_code="LT02",
                             conversation_id=None, now=NOW)  # fmt: skip
    assert held is not None
    async with tenant_session(app_sessions, tenant_id) as session:
        owner = await session.get(Resource, held.resource_id)
        other = await session.scalar(select(Resource).where(Resource.id != held.resource_id))
    assert owner is not None and other is not None
    owner_user = await _user_of(app_sessions, tenant_id, owner)
    other_user = next(u for u in users if u != owner_user)
    confirmed = await agenda.confirm(app_sessions, tenant_id, held.booking_id,
                                     user_id=other_user, now=NOW)  # fmt: skip
    assert confirmed.resource_id == other.id  # quem confirma é quem vai


async def _user_of(app: Sessions, tenant_id: uuid.UUID, resource: Resource) -> uuid.UUID:
    async with tenant_session(app, tenant_id) as session:
        user = await session.scalar(
            select(TenantMember.user_id).where(TenantMember.id == resource.member_id)
        )
    assert user is not None
    return user
