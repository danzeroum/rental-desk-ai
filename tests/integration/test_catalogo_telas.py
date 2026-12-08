# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Fase 6 do redesenho (D070): Datas e calendários com abas e Planilha com resumo no topo e barra
de aprovação fixa. Só telas: as rotas são as de antes."""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.core.config import Settings
from app.importer.model import WorkbookData
from app.importer.sample import build_sample
from app.importer.workbook import build_workbook
from app.models import Tenant
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import Sessions, Team, _upload, team  # noqa: F401

pytestmark = pytest.mark.integration
GONE = "CASA09"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def _without(code: str) -> WorkbookData:
    data = build_sample(2026)
    data.properties = [p for p in data.properties if p.code != code]
    data.rates = [r for r in data.rates if r.property_code != code]
    data.blocks = [b for b in data.blocks if b.property_code != code]
    return data


def _form(page: str, action: str) -> str:
    return page.split(f'action="{action}"', 1)[1].split(">", 1)[0]


def _approve(panel: PanelClient, data: WorkbookData) -> str:
    location = str(_upload(panel, build_workbook(data)).headers["location"])
    assert panel.post(f"{location}/aprovar").status_code == 303
    return location


async def test_removing_a_house_asks_naming_it(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    _approve(panel, build_sample(2026))
    location = str(_upload(panel, build_workbook(_without(GONE))).headers["location"])
    page = panel.get(location).text
    approve = _form(page, f"{location}/aprovar")
    found = re.search(r'data-confirmar="([^"]+)"', approve)
    assert found and GONE in html.unescape(found.group(1))
    assert html.unescape(found.group(1)) == f"Aprovar a versão 2 e tirar {GONE} do catálogo?"
    # Resumo no topo e a barra de ação (Aprovar visível sem rolar a tabela).
    assert page.index('<div class="resumo">') < page.index("<table")
    assert '<p class="numero menos">\u22121</p>' in page and f'<p class="dica">{GONE}</p>' in page
    assert page.index('<div class="barra-acao">') > page.index("</table>")
    assert "Recusar" in page.split('<div class="barra-acao">')[1]
    # Sem casa saindo, aprovar não pede confirmação.
    panel.post(f"{location}/recusar")
    again = str(_upload(panel, build_workbook(build_sample(2026))).headers["location"])
    assert "data-confirmar" not in _form(panel.get(again).text, f"{again}/aprovar")


async def test_planilha_shows_live_and_waiting_versions_on_top(
    panel: PanelClient, team: Team
) -> None:
    panel.login(team.gestor_email)
    empty = panel.get("/painel/dados").text
    assert "Nenhuma versão aprovada" in empty and "Aguardando aprovação" not in empty
    assert '<label class="envio">' in empty and 'type="file" name="arquivo"' in empty
    assert "Usar Planilha Google em vez de arquivo" in empty
    _approve(panel, build_sample(2026))
    waiting = str(_upload(panel, build_workbook(_without(GONE))).headers["location"])
    page = panel.get("/painel/dados").text
    top = page.split('<section class="cartao">', 1)[0]
    assert "Versão 1" in top and "Versão 2" in top
    assert f'<a class="botao" href="{waiting}">Conferir e aprovar</a>' in top


async def test_blocks_confirm_at_the_end_and_stale_notice(
    panel: PanelClient, team: Team, ops_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel/bloqueios").text
    assert "As datas ainda não foram confirmadas." in page
    assert page.index("Bloqueios a partir de hoje") < page.index("As datas acima estão certas")
    assert 'aria-current="page">Bloqueios</a>' in page
    async with ops_sessions() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == team.tenant_id).values(
            availability_updated_at=panel.clock.now - timedelta(hours=26)))  # fmt: skip
    assert "Última confirmação há 26 h." in panel.get("/painel/bloqueios").text
    assert panel.post("/painel/bloqueios/confirmar").status_code == 303
    assert '<p class="aviso ok" role="status">' in panel.get("/painel/bloqueios").text


async def test_calendars_empty_state_shows_ical_help(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel/calendarios").text
    vazio = page.split('<div class="vazio">', 1)[1].split("</div>", 1)[0]
    assert "Nenhum calendário ligado" in vazio and "Exportar calendário" in vazio
    assert 'aria-current="page">Calendários (iCal)</a>' in page and "<table" not in page


async def test_broker_sees_only_the_blocks_tab(panel: PanelClient, team: Team) -> None:
    panel.login(team.corretor_email)
    page = panel.get("/painel/bloqueios").text
    assert "<h1>Datas e calendários</h1>" in page and "Calendários (iCal)" not in page
    assert panel.get("/painel/calendarios").status_code == 403
