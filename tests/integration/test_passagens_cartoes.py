# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Fase 2 do redesenho (D071): passagens em cartões, assumir via HTMX, tempo de espera, wa.me e
desfecho pelo corretor que assumiu. O foco é o limite de permissão do desfecho."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import (
    AuditLog,
    Contact,
    Conversation,
    Handoff,
    PrivacyNotice,
    SearchResult,
    Tenant,
)
from app.models.enums import HandoffStatus, MemberRole
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import (  # noqa: F401
    Sessions,
    Team,
    _approve_sample,
    _handoff,
    _member,
    team,
)

pytestmark = pytest.mark.integration
PHONE = "+5511977776666"
HTMX = {"HX-Request": "true"}


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _new_handoff(app: Sessions, tenant_id: uuid.UUID) -> uuid.UUID:
    """Outra passagem na mesma imobiliária (reaproveita o aviso de privacidade versão 1)."""
    async with tenant_session(app, tenant_id) as session:
        notice_id = await session.scalar(select(PrivacyNotice.id).limit(1))
        if notice_id is None:
            notice = PrivacyNotice(
                tenant_id=tenant_id, version=1, content="Aviso", content_hash="0" * 64
            )
            session.add(notice)
            await session.flush()
            notice_id = notice.id
        contact = Contact(tenant_id=tenant_id, phone_e164=f"+55119{uuid.uuid4().int % 10**8:08d}")
        session.add(contact)
        await session.flush()
        conversation = Conversation(
            tenant_id=tenant_id, contact_id=contact.id, privacy_notice_id=notice_id
        )
        session.add(conversation)
        await session.flush()
        handoff = Handoff(
            tenant_id=tenant_id, conversation_id=conversation.id, reason="human",
            summary={"pedido": {"guests": 4}},
        )  # fmt: skip
        session.add(handoff)
        await session.flush()
        return handoff.id


async def _outcome_events(app: Sessions, tenant_id: uuid.UUID) -> list[dict[str, str]]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(
            select(AuditLog.payload).where(AuditLog.event_type == "handoff_outcome")
        )
        return [dict(p) for p in rows]


async def _state(app: Sessions, tenant_id: uuid.UUID, handoff_id: uuid.UUID) -> Handoff:
    async with tenant_session(app, tenant_id) as session:
        handoff = await session.get(Handoff, handoff_id)
    assert handoff is not None
    return handoff


async def test_assigned_broker_sets_outcome_and_trail_records_who(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    handoff_id = await _handoff(app_sessions, team.tenant_id)
    panel.login(team.corretor_email)
    panel.post(f"/painel/passagens/{handoff_id}/assumir")
    done = panel.post(f"/painel/passagens/{handoff_id}/desfecho", {"outcome": "won"})
    assert done.status_code == 303
    handoff = await _state(app_sessions, team.tenant_id, handoff_id)
    assert handoff.status == HandoffStatus.CLOSED and handoff.outcome_by == team.corretor_id
    events = await _outcome_events(app_sessions, team.tenant_id)
    assert events[-1] == {"handoff_id": str(handoff_id), "outcome": "won",
                          "user_id": str(team.corretor_id), "as": "responsavel"}  # fmt: skip


async def test_other_broker_gets_403_and_nothing_changes(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    other_id, other_email = await _member(app_sessions, team.tenant_id, MemberRole.CORRETOR)
    handoff_id = await _handoff(app_sessions, team.tenant_id)
    still_open = await _new_handoff(app_sessions, team.tenant_id)
    panel.login(team.corretor_email)
    panel.post(f"/painel/passagens/{handoff_id}/assumir")
    panel.post("/sair")
    panel.login(other_email)  # cada usuário entra uma vez: o cliente de teste guarda um TOTP só
    # Ninguém assumiu: corretor não fecha passagem aberta.
    open_refused = panel.post(f"/painel/passagens/{still_open}/desfecho", {"outcome": "won"})
    assert open_refused.status_code == 403
    page = panel.get("/painel/passagens").text
    assert "Assumida por Corretor" in page and PHONE not in page and "wa.me" not in page
    assert "Como terminou?" not in page
    for value in ("won", "lost", "pending"):
        refused = panel.post(f"/painel/passagens/{handoff_id}/desfecho", {"outcome": value})
        assert refused.status_code == 403
    handoff = await _state(app_sessions, team.tenant_id, handoff_id)
    assert handoff.status == HandoffStatus.ASSUMED and handoff.outcome is None
    assert await _outcome_events(app_sessions, team.tenant_id) == []
    assert other_id != team.corretor_id


async def test_manager_keeps_full_permission(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    handoff_id = await _handoff(app_sessions, team.tenant_id)
    panel.login(team.corretor_email)
    panel.post(f"/painel/passagens/{handoff_id}/assumir")
    panel.post("/sair")
    panel.login(team.gestor_email)
    page = panel.get("/painel/passagens").text
    assert "Como terminou?" in page and f"https://wa.me/{PHONE[1:]}" in page
    assert (
        panel.post(f"/painel/passagens/{handoff_id}/desfecho", {"outcome": "lost"}).status_code
        == 303
    )
    events = await _outcome_events(app_sessions, team.tenant_id)
    assert events[-1]["user_id"] == str(team.gestor_id) and events[-1]["as"] == "gestor"


async def test_assume_with_htmx_returns_only_the_card(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    other_id, other_email = await _member(app_sessions, team.tenant_id, MemberRole.CORRETOR)
    handoff_id = await _handoff(app_sessions, team.tenant_id)
    panel.login(team.corretor_email)
    page = panel.get("/painel/passagens").text
    assert f'hx-post="/painel/passagens/{handoff_id}/assumir"' in page
    card = panel.post(f"/painel/passagens/{handoff_id}/assumir", headers=HTMX)
    assert card.status_code == 200 and card.text.lstrip().startswith('<article class="passagem')
    assert "Assumida por você" in card.text and "<html" not in card.text
    assert f"https://wa.me/{PHONE[1:]}" in card.text and "Como terminou?" in card.text
    panel.post("/sair")
    panel.login(other_email)  # chegou atrasado: o cartão volta com o estado atual e o aviso
    late = panel.post(f"/painel/passagens/{handoff_id}/assumir", headers=HTMX)
    assert late.status_code == 200 and 'class="aviso alerta"' in late.text
    assert "Assumida por Corretor" in late.text and "Assumida por você" not in late.text
    assert other_id != team.corretor_id


async def _set_contact(
    app: Sessions, tenant_id: uuid.UUID, handoff_id: uuid.UUID, **values: object
) -> None:
    async with tenant_session(app, tenant_id) as session:
        contact_id = await session.scalar(
            select(Conversation.contact_id)
            .join(Handoff, Handoff.conversation_id == Conversation.id)
            .where(Handoff.id == handoff_id)
        )
        await session.execute(update(Contact).where(Contact.id == contact_id).values(**values))


async def test_no_whatsapp_link_for_telegram_or_simulator(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    telegram = await _handoff(app_sessions, team.tenant_id)
    simulated = await _new_handoff(app_sessions, team.tenant_id)
    await _set_contact(app_sessions, team.tenant_id, telegram, phone_e164=None,
                       channel="telegram", external_user_id="900000777")  # fmt: skip
    await _set_contact(app_sessions, team.tenant_id, simulated, phone_e164="+5500999990001")
    panel.login(team.gestor_email)
    for handoff_id in (telegram, simulated):
        card = panel.post(f"/painel/passagens/{handoff_id}/assumir", headers=HTMX).text
        assert "wa.me" not in card and "Assumida por você" in card
    page = panel.get("/painel/passagens").text
    assert "Telegram 900000777" in page and "Simulador" in page


async def test_long_wait_is_highlighted(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    old = await _handoff(app_sessions, team.tenant_id)
    fresh = await _new_handoff(app_sessions, team.tenant_id)
    async with tenant_session(app_sessions, team.tenant_id) as session:
        await session.execute(
            update(Handoff).where(Handoff.id == old)
            .values(created_at=func.now() - timedelta(minutes=38))
        )  # fmt: skip
    panel.clock.now = datetime.now(UTC)  # idade vem do created_at do banco; antes do login
    panel.login(team.corretor_email)
    page = panel.get("/painel/passagens").text
    old_card = page.split(f'id="passagem-{old}"')[0].rsplit("<article", 1)[1]
    fresh_card = page.split(f'id="passagem-{fresh}"')[0].rsplit("<article", 1)[1]
    assert "espera-longa" in old_card and "espera-longa" not in fresh_card


async def test_chosen_option_shows_title_estimate_and_disclaimer(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    _approve_sample(panel)
    handoff_id = await _handoff(app_sessions, team.tenant_id)
    async with tenant_session(app_sessions, team.tenant_id) as session:
        handoff = await session.get(Handoff, handoff_id)
        tenant = await session.get(Tenant, team.tenant_id)
        assert handoff is not None and tenant is not None and tenant.active_snapshot_id
        handoff.summary = {"pedido": {"guests": 8, "modality": "temporada",
                                      "check_in": "2026-12-28", "check_out": "2027-01-02"},
                           "casa_escolhida": "CASA03"}  # fmt: skip
        session.add(SearchResult(
            tenant_id=team.tenant_id, conversation_id=handoff.conversation_id,
            snapshot_id=tenant.active_snapshot_id, query={},
            results=[{"code": "CASA03", "total_cents": 640_000}],
        ))  # fmt: skip
    page = panel.get("/painel/passagens").text
    assert "CASA03 · " in page and "R$ 6.400,00 por 5 noites" in page
    assert "Valor estimado, sujeito à confirmação do corretor." in page


async def test_option_without_search_shows_no_value(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    await _handoff(app_sessions, team.tenant_id)
    panel.login(team.gestor_email)
    page = panel.get("/painel/passagens").text
    assert "CASA03" in page and "Valor estimado" not in page and "R$" not in page


async def test_each_role_lands_on_its_page(panel: PanelClient, team: Team) -> None:
    corretor = panel.login(team.corretor_email)
    assert corretor.headers["location"] == "/painel/passagens"
    panel.post("/sair")
    gestor = panel.login(team.gestor_email)
    assert gestor.headers["location"] == "/painel"


async def test_empty_state(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel/passagens").text
    assert 'class="vazio"' in page and "Nenhuma passagem esperando" in page
    assert '<a href="?show=abertas" aria-current="page">' in page


async def test_card_warns_team_when_guest_notice_is_held(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    """D096: aviso dos 60 min retido fora da janela de 24 h aparece no cartão da passagem aberta."""
    handoff_id = await _handoff(app_sessions, team.tenant_id)
    panel.login(team.gestor_email)
    assert "ainda não foi avisado da demora" not in panel.get("/painel/passagens").text
    async with tenant_session(app_sessions, team.tenant_id) as session:
        await session.execute(
            update(Handoff).where(Handoff.id == handoff_id)
            .values(guest_notice_blocked_at=datetime.now(UTC))
        )  # fmt: skip
    page = panel.get("/painel/passagens").text
    assert "ainda não foi avisado da demora" in page and "mais de 24 h" in page
