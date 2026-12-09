# ruff: noqa: F811 - as fixtures `world`, `redis` e `keyring` vêm de test_handoffs/test_pipeline
"""Painel da agenda de visitas (D085 etapa 4, D089): configurações do gestor, conexão do Google
Agenda por corretor (state de uso único, preso ao usuário), confirmar e recusar a visita pelo
painel, botões no cartão da passagem e CSP que deixa o formulário terminar no Google."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select, update

from app.adapters.google_calendar import FakeGoogleCalendar
from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import Booking, CalendarConnection, Resource, Tenant, TenantMember
from app.models.enums import MemberRole
from app.workers import agenda
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_handoffs import World, team, world  # noqa: F401
from tests.integration.test_panel_manager import _member
from tests.integration.test_pipeline import keyring, redis  # noqa: F401

pytestmark = pytest.mark.integration
GOOGLE = "https://accounts.google.com/"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _agenda_on(world: World, panel: PanelClient) -> FakeGoogleCalendar:
    """Agenda ligada; o painel usa o Google de mentira e o relógio do mundo."""
    google = FakeGoogleCalendar()
    sync, visits = panel.app.state.agenda_sync, panel.app.state.visits
    sync.api, sync.clock, visits.clock = google, world.clock, world.clock
    visits.gateway = world.gateway  # um só WhatsApp de mentira (ids de envio únicos)
    async with tenant_session(world.app, world.tenant) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == world.tenant)
            .values(agenda_config={"enabled": True})
        )  # fmt: skip
    return google


async def _hold(world: World) -> Booking:
    slots = await agenda.offer_slots(world.app, world.tenant, property_code="CASA03",
                                     now=world.clock.now)  # fmt: skip
    held = await agenda.hold(world.app, world.tenant, start=slots[0].start,
                             property_code="CASA03", conversation_id=None,
                             now=world.clock.now)  # fmt: skip
    assert held is not None
    return await _booking(world, held.booking_id)


async def _booking(world: World, booking_id: uuid.UUID) -> Booking:
    async with tenant_session(world.app, world.tenant) as session:
        booking = await session.get(Booking, booking_id)
    assert booking is not None
    return booking


async def _owner(world: World, booking: Booking) -> uuid.UUID:
    async with tenant_session(world.app, world.tenant) as session:
        user = await session.scalar(
            select(TenantMember.user_id)
            .join(Resource, Resource.member_id == TenantMember.id)
            .where(Resource.id == booking.resource_id)
        )  # fmt: skip
    assert user is not None
    return user


_TOTP: dict[str, str] = {}
"""Segredo TOTP de cada e-mail já cadastrado (e-mails são únicos por teste)."""


def _login(panel: PanelClient, email: str) -> None:
    panel.totp_secret = _TOTP.get(email)
    panel.login(email)
    assert panel.totp_secret is not None
    _TOTP[email] = panel.totp_secret


def _switch(panel: PanelClient, email: str) -> None:
    """Sai e entra como outra pessoa da equipe."""
    panel.post("/sair")
    _login(panel, email)


# --- Página e configurações ----------------------------------------------------------------------


async def test_manager_sees_the_agenda_and_saves_settings_within_range(
    world: World, panel: PanelClient
) -> None:
    await _agenda_on(world, panel)
    _, gestor = await _member(world.app, world.tenant, MemberRole.GESTOR)
    await _member(world.app, world.tenant, MemberRole.CORRETOR)
    _login(panel, gestor)
    page = panel.get("/painel/agenda")
    assert page.status_code == 200
    assert "Configurações da agenda" in page.text and "Novas ofertas após recusa" in page.text
    assert "Apenas agenda interna" in page.text  # situação do corretor, vista pelo gestor
    assert 'style="' not in page.text
    csp = page.headers["content-security-policy"]
    assert "form-action 'self' https://accounts.google.com" in csp

    form = {"enabled": "1", "duration_minutes": "45", "step_minutes": "30",
            "buffer_minutes": "15", "min_notice_minutes": "120", "horizon_days": "10",
            "hold_minutes": "240", "max_reoffers": "3"}  # fmt: skip
    saved = panel.post("/painel/agenda/configuracoes", form)
    assert saved.status_code == 303 and saved.headers["location"].endswith("aviso=config")
    async with tenant_session(world.app, world.tenant) as session:
        tenant = await session.get(Tenant, world.tenant)
    assert tenant is not None and tenant.agenda_config["max_reoffers"] == 3
    assert tenant.agenda_config["enabled"] is True

    for value in ("6", "-1", "dois"):
        bad = panel.post("/painel/agenda/configuracoes", {**form, "max_reoffers": value})
        assert bad.headers["location"] == "/painel/agenda?erro=config-max_reoffers"
    shown = panel.get("/painel/agenda?erro=config-max_reoffers").text
    assert "Novas ofertas após recusa: use um número de 0 a 5." in shown
    assert "<script>" not in panel.get("/painel/agenda?erro=<script>").text


async def test_broker_settings_post_is_forbidden(world: World, panel: PanelClient) -> None:
    await _agenda_on(world, panel)
    _, corretor = await _member(world.app, world.tenant, MemberRole.CORRETOR)
    _login(panel, corretor)
    page = panel.get("/painel/agenda").text
    assert "Configurações da agenda" not in page and "Conectar Google Agenda" in page
    assert panel.post("/painel/agenda/configuracoes", {"max_reoffers": "1"}).status_code == 403


async def test_without_google_client_the_panel_says_unavailable(
    world: World, panel: PanelClient
) -> None:
    panel.app.state.agenda_sync.api = None  # sem GOOGLE_OAUTH_CLIENT_ID
    _, corretor = await _member(world.app, world.tenant, MemberRole.CORRETOR)
    _login(panel, corretor)
    assert "ainda não está disponível neste servidor" in panel.get("/painel/agenda").text
    blocked = panel.post("/painel/agenda/google/conectar")
    assert blocked.headers["location"] == "/painel/agenda?erro=indisponivel"


# --- Google Agenda: conectar, retorno e desconectar ----------------------------------------------


def _authorize(panel: PanelClient) -> str:
    response = panel.post("/painel/agenda/google/conectar")
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith(GOOGLE)
    [state] = parse_qs(urlparse(location).query)["state"]
    assert len(state) >= 40
    return state


async def test_broker_connects_own_google_with_single_use_state(
    world: World, panel: PanelClient
) -> None:
    google = await _agenda_on(world, panel)
    ana_id, ana = await _member(world.app, world.tenant, MemberRole.CORRETOR)
    _, bia = await _member(world.app, world.tenant, MemberRole.CORRETOR)
    _login(panel, ana)
    state = _authorize(panel)
    back = panel.get(f"/painel/agenda/google/retorno?state={state}&code=abc")
    assert back.headers["location"] == "/painel/agenda?aviso=google"
    page = panel.get("/painel/agenda?aviso=google").text
    assert "Google Agenda conectado." in page and "Conectado" in page and "Desconectar" in page
    assert "access-abc" not in page and "refresh-abc" not in page
    async with tenant_session(world.app, world.tenant) as session:
        conn = await session.scalar(select(CalendarConnection))
    assert conn is not None and conn.connected_by == ana_id
    assert google.calls == ["exchange_code"]

    reused = panel.get(f"/painel/agenda/google/retorno?state={state}&code=abc")
    assert reused.headers["location"] == "/painel/agenda?erro=state"
    cancelled = panel.get(f"/painel/agenda/google/retorno?state={_authorize(panel)}&error=x")
    assert cancelled.headers["location"] == "/painel/agenda?erro=cancelado"
    refused = panel.get(f"/painel/agenda/google/retorno?state={_authorize(panel)}&code=negado")
    assert refused.headers["location"] == "/painel/agenda?erro=recusado"

    # O state é de quem pediu: outra pessoa da equipe não termina a conexão da Ana.
    stolen = _authorize(panel)
    _switch(panel, bia)
    other = panel.get(f"/painel/agenda/google/retorno?state={stolen}&code=abc")
    assert other.headers["location"] == "/painel/agenda?erro=state"
    # Corretor não desconecta a agenda de outro.
    assert panel.post("/painel/agenda/google/desconectar",
                      {"resource": str(conn.resource_id)}).status_code == 403  # fmt: skip
    assert panel.post("/painel/agenda/google/desconectar",
                      {"resource": "nao-e-uuid"}).status_code == 400  # fmt: skip

    _switch(panel, ana)
    gone = panel.post("/painel/agenda/google/desconectar", {"resource": str(conn.resource_id)})
    assert gone.headers["location"] == "/painel/agenda?aviso=google-saiu"
    assert google.revoked == ["refresh-abc"]
    assert "Conectar Google Agenda" in panel.get("/painel/agenda").text


async def test_manager_sees_every_broker_and_can_disconnect_any(
    world: World, panel: PanelClient
) -> None:
    await _agenda_on(world, panel)
    _, ana = await _member(world.app, world.tenant, MemberRole.CORRETOR)
    _, gestor = await _member(world.app, world.tenant, MemberRole.GESTOR)
    _login(panel, ana)
    panel.get(f"/painel/agenda/google/retorno?state={_authorize(panel)}&code=ana")
    _switch(panel, gestor)
    page = panel.get("/painel/agenda").text
    assert "Conectado" in page and "Conectar Google Agenda" not in page  # gestor não conecta
    assert panel.post("/painel/agenda/google/conectar").status_code == 403
    async with tenant_session(world.app, world.tenant) as session:
        conn = await session.scalar(select(CalendarConnection))
    assert conn is not None
    gone = panel.post("/painel/agenda/google/desconectar", {"resource": str(conn.resource_id)})
    assert gone.headers["location"] == "/painel/agenda?aviso=google-saiu"
    async with tenant_session(world.app, world.tenant) as session:
        assert await session.scalar(select(CalendarConnection)) is None


# --- Confirmar e recusar pelo painel -------------------------------------------------------------


async def test_panel_confirms_and_declines_visits_with_permission_per_broker(
    world: World, panel: PanelClient
) -> None:
    await _agenda_on(world, panel)
    first = await _member(world.app, world.tenant, MemberRole.CORRETOR)
    second = await _member(world.app, world.tenant, MemberRole.CORRETOR)
    _, gestor = await _member(world.app, world.tenant, MemberRole.GESTOR)
    emails = {first[0]: first[1], second[0]: second[1]}
    booking = await _hold(world)
    owner = await _owner(world, booking)
    stranger = next(email for user, email in emails.items() if user != owner)

    _login(panel, stranger)  # corretor de outra visita: nem vê nem age
    assert "Nenhuma visita nos próximos dias" in panel.get("/painel/agenda").text
    assert panel.post(f"/painel/visitas/{booking.id}/confirmar").status_code == 403
    assert panel.post(f"/painel/visitas/{booking.id}/recusar").status_code == 403

    _switch(panel, emails[owner])
    page = panel.get("/painel/agenda").text
    assert "Pré-agendada" in page and "Confirmar visita" in page and "Outro horário" in page
    done = panel.post(f"/painel/visitas/{booking.id}/confirmar")
    # Visita sem conversa: o cliente não pode ser avisado por mensagem automática.
    assert done.headers["location"] == "/painel/agenda?aviso=confirmada-sem-aviso"
    assert (await _booking(world, booking.id)).status == "confirmed"
    # Visita confirmada ainda pode ser recusada (libera o horário e apaga o evento externo).
    freed = panel.post(f"/painel/visitas/{booking.id}/recusar")
    assert freed.headers["location"] == "/painel/agenda?aviso=equipe"
    assert (await _booking(world, booking.id)).status == "cancelled"
    again = panel.post(f"/painel/visitas/{booking.id}/recusar")
    assert again.headers["location"] == "/painel/agenda?erro=liberado"
    assert "Esse horário já não está reservado." in panel.get(again.headers["location"]).text

    _switch(panel, gestor)  # gestor age em qualquer visita
    other = await _hold(world)
    declined = panel.post(f"/painel/visitas/{other.id}/recusar", {"next": "https://mal.example"})
    assert declined.headers["location"] == "/painel/agenda?aviso=equipe"  # next externo ignorado
    assert (await _booking(world, other.id)).status == "cancelled"


async def test_handoff_card_shows_visit_buttons_and_panel_confirmation_tells_the_client(
    world: World, panel: PanelClient
) -> None:
    await team(world)
    await _agenda_on(world, panel)
    _, gestor = await _member(world.app, world.tenant, MemberRole.GESTOR)
    await world.say("Quero agendar uma visita na CASA03")
    await world.say("1")
    async with tenant_session(world.app, world.tenant) as session:
        booking = await session.scalar(select(Booking))
    assert booking is not None and booking.handoff_id is not None

    _login(panel, gestor)
    card = panel.get("/painel/passagens").text
    assert "Visita pré-agendada" in card and "Confirmar visita" in card
    assert f"/painel/visitas/{booking.id}/recusar" in card
    done = panel.post(f"/painel/visitas/{booking.id}/confirmar",
                      {"next": "/painel/passagens?show=abertas"})  # fmt: skip
    assert done.headers["location"] == "/painel/passagens?show=abertas&aviso=confirmada"
    assert (await _booking(world, booking.id)).status == "confirmed"
    assert "Visita confirmada:" in panel.get("/painel/passagens?show=todas").text
