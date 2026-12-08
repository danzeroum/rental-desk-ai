# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Fase 4 do redesenho (D073): Início do gestor como lista "Para resolver" + situação geral."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from sqlalchemy import func, update

from app.core.config import Settings
from app.core.rls import tenant_session
from app.importer.sample import build_sample
from app.importer.workbook import build_workbook
from app.models import CalendarFeed, Tenant, TenantChannel
from app.models.enums import TenantStatus
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import Sessions, Team, _upload, team  # noqa: F401
from tests.integration.test_passagens_cartoes import _new_handoff

pytestmark = pytest.mark.integration


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _in_day(app: Sessions, team: Team, ops: Sessions) -> None:
    """Imobiliária ativa e com as datas confirmadas agora: nada pendente."""
    async with ops() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == team.tenant_id).values(
            status=TenantStatus.ACTIVE, availability_updated_at=func.now()))  # fmt: skip


def _fila(page: str) -> list[str]:
    return re.findall(r'<div class="fila-item[^"]*">.*?<strong>([^<]+)</strong>', page, re.S)


def _botoes(page: str) -> list[int]:
    itens = page.split('<div class="fila-item')[1:]
    return [item.split("</div>\n  </div>")[0].count('class="botao') for item in itens]


async def test_stopped_telegram_comes_before_open_handoffs(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _in_day(app_sessions, team, ops_sessions)
    async with tenant_session(app_sessions, team.tenant_id) as session:
        session.add(TenantChannel(tenant_id=team.tenant_id, channel="telegram", enabled=True))
    for _ in range(2):
        await _new_handoff(app_sessions, team.tenant_id)
    panel.login(team.gestor_email)
    page = panel.get("/painel").text
    fila = _fila(page)
    assert fila[0] == "Telegram parou de responder"
    assert fila[1] == "2 passagens esperando corretor"
    assert len(fila) == 2 and _botoes(page) == [1, 1]
    assert '<div class="fila-item erro">' in page and "2 itens · do mais urgente" in page
    assert "A mais antiga há 0 min: 4 pessoas." in page
    # O número do Início no menu é o tamanho da lista.
    assert '<span class="contagem" aria-label="2 pendentes">2</span>' in page


async def test_nothing_pending_shows_all_clear(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _in_day(app_sessions, team, ops_sessions)
    panel.login(team.gestor_email)
    page = panel.get("/painel").text
    assert "Tudo em dia" in page and "fila-item" not in page
    assert "<h1>Para resolver</h1>" in page and "Situação geral" in page
    assert "Nenhum canal ligado" in page and "Nenhuma versão aprovada" in page


async def test_pause_asks_for_confirmation_and_resume_does_not(
    panel: PanelClient, team: Team
) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel").text
    form = page.split('action="/painel/pausa"', 1)[1].split("</form>", 1)[0]
    assert 'data-confirmar="Pausar o atendimento de Imobiliária Sol?"' in form
    assert "Pausar o atendimento…" in form
    panel.post("/painel/pausa", {"action": "pausar"})
    paused = panel.get("/painel").text.split('action="/painel/pausa"', 1)[1].split("</form>")[0]
    assert "data-confirmar" not in paused and "Retomar o assistente" in paused


async def test_draft_failing_calendar_and_onboarding_items(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    async with ops_sessions() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == team.tenant_id).values(
            status=TenantStatus.ONBOARDING))  # fmt: skip
    async with tenant_session(app_sessions, team.tenant_id) as session:
        session.add(CalendarFeed(
            tenant_id=team.tenant_id, property_code="CASA-07", label="Airbnb",
            url_enc=b"x", url_hint="airbnb.com/…123", consecutive_failures=3))  # fmt: skip
    panel.login(team.gestor_email)
    location = str(_upload(panel, build_workbook(build_sample(2026))).headers["location"])
    page = panel.get("/painel").text
    fila = _fila(page)
    assert "Versão 1 da planilha aguarda aprovação" in fila
    assert f'href="{location}">Conferir e aprovar</a>' in page
    assert "Calendário da CASA-07 falhou 3 vezes" in fila
    assert any(t.startswith("Implantação: ") for t in fila)
    # Ordem: alertas (datas, planilha) antes de info (calendário, implantação).
    assert fila.index("Datas das casas ainda não confirmadas") < fila.index(
        "Calendário da CASA-07 falhou 3 vezes")  # fmt: skip
    assert panel.post(f"{location}/aprovar").status_code == 303
    page = panel.get("/painel").text
    assert "Versão 1 da planilha aguarda aprovação" not in page
    assert re.search(r"casas? na versão 1, no ar desde \d\d/\d\d", page)


async def test_broker_home_hides_manager_items_and_overview(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    async with tenant_session(app_sessions, team.tenant_id) as session:
        session.add(TenantChannel(tenant_id=team.tenant_id, channel="telegram", enabled=True))
    await _new_handoff(app_sessions, team.tenant_id)
    panel.login(team.corretor_email)
    page = panel.get("/painel").text
    assert _fila(page)[0] == "1 passagem esperando corretor"
    assert "Telegram" not in "".join(_fila(page)) and "Situação geral" not in page
