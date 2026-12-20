# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Fase 3 do redesenho (D072): barra lateral por áreas com contagens, barra inferior no celular,
/painel/menu e faixa do modo suporte com motivo e "Encerrar modo suporte"."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from sqlalchemy import select, update

from app.core.config import Settings
from app.core.rls import global_session, tenant_session
from app.models import AppUser, AuditLog, Tenant, TenantChannel
from app.models.enums import TenantStatus
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_panel_manager import Sessions, Team, team  # noqa: F401
from tests.integration.test_passagens_cartoes import _new_handoff

pytestmark = pytest.mark.integration


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def _lateral(page: str) -> str:
    return page.split('<nav class="lateral', 1)[1].split("</nav>", 1)[0]


def _inferior(page: str) -> str:
    return page.split('<nav class="barra-inferior"', 1)[1].split("</nav>", 1)[0]


def _itens(fragmento: str) -> list[str]:
    return re.findall(r"<span>([^<]+)</span>", fragmento)


async def _operator(app: Sessions) -> str:
    user_id, email, hashed = user_with_password("op")
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=email, display_name="Op", password_hash=hashed,
                            is_operator=True))  # fmt: skip
    return email


async def test_broker_sees_only_attendance(panel: PanelClient, team: Team) -> None:
    panel.login(team.corretor_email)
    page = panel.get("/painel/passagens").text
    assert _itens(_lateral(page)) == [
        "Passagens", "Agenda de visitas", "Datas e calendários", "Propostas e lances",
        "Divulgar imóveis",
        "Meus avisos", "Ajuda",
    ]  # fmt: skip
    assert "Catálogo" not in _lateral(page) and "Planilha" not in page.split("<main")[0]
    inferior = _inferior(page)
    assert re.findall(r"</svg>(\w+)", inferior) == ["Passagens", "Datas", "Agenda", "Eu"]
    # O menu não dá permissão nenhuma: as rotas do gestor continuam fechadas.
    assert panel.get("/painel/dados").status_code == 403
    assert panel.get("/painel/configuracoes").status_code == 403


async def test_manager_sees_the_four_areas_and_current_item(
    panel: PanelClient, team: Team, ops_sessions: Sessions
) -> None:
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == team.tenant_id).values(status=TenantStatus.ONBOARDING)
        )
    panel.login(team.gestor_email)
    page = panel.get("/painel/passagens").text
    lateral = _lateral(page)
    for grupo in ("Atendimento", "Catálogo", "Resultados", "Configurações"):
        assert f'<p class="grupo">{grupo}</p>' in lateral
    assert _itens(lateral)[:2] == ["Início", "Implantação"]  # implantação no topo até concluir
    assert 'href="/painel/passagens" aria-current="page"' in lateral
    assert lateral.count('aria-current="page"') == 1
    assert re.findall(r"</svg>(\w+)", _inferior(page)) == ["Passagens", "Datas", "Início", "Menu"]
    assert page.startswith("<!doctype html>")


async def test_open_handoffs_counted_in_menu_and_bottom_bar(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    for _ in range(3):
        await _new_handoff(app_sessions, team.tenant_id)
    panel.login(team.corretor_email)
    page = panel.get("/painel/bloqueios").text
    assert '<span class="contagem" aria-label="3 pendentes">3</span>' in _lateral(page)
    assert '<span class="contagem" aria-label="3 abertas">3</span>' in _inferior(page)


async def test_alerts_in_menu_and_implantation_moves_when_done(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    async with tenant_session(app_sessions, team.tenant_id) as session:
        session.add(TenantChannel(tenant_id=team.tenant_id, channel="telegram", enabled=True))
    panel.login(team.gestor_email)
    lateral = _lateral(panel.get("/painel").text)
    assert re.search(r"Datas e calendários</span>\s*<span class=\"contagem alerta\"", lateral)
    assert re.search(r"Canais</span>\s*<span class=\"contagem erro\"", lateral)
    async with tenant_session(app_sessions, team.tenant_id) as session:
        await session.execute(update(Tenant).values(status=TenantStatus.ACTIVE))
    itens = _itens(_lateral(panel.get("/painel").text))
    assert itens[1] == "Passagens" and itens[-3] == "Implantação"  # agora em Configurações


async def test_menu_page_and_tabs_keep_every_page_reachable(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    menu = panel.get("/painel/menu").text
    assert (
        '<nav class="lateral sempre"' in menu and 'href="/painel/menu" aria-current="page"' in menu
    )
    assert 'href="/painel/acessos"' in panel.get("/painel/titular").text
    assert 'href="/painel/calendarios"' in panel.get("/painel/bloqueios").text
    assert 'href="/painel/sombra"' in panel.get("/painel/implantacao").text
    assert "<h1>Equipe e plantão</h1>" in panel.get("/painel/equipe").text


async def test_support_banner_and_end_support(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(await _operator(app_sessions))
    target = {"tenant_id": str(team.tenant_id)}
    entered = panel.post("/painel/escolher", {**target, "motivo": "incidente", "detalhe": "fila"})
    assert entered.status_code == 303
    page = panel.get("/painel").text
    faixa = page.split('<div class="faixa-suporte"', 1)[1].split("</div>", 1)[0]
    assert "Modo suporte em Imobiliária Sol" in faixa
    assert "motivo: Incidente ou falha (fila)" in faixa
    assert re.search(r"desde \d\d:\d\d", faixa) and "Encerrar modo suporte" in faixa
    assert "Área do operador" in _lateral(page)

    ended = panel.post("/operador/encerrar-suporte")
    assert ended.status_code == 303 and ended.headers["location"] == "/operador"
    session = panel.run(panel.app.state.auth.get_session, panel.http.cookies.get("rd_session"))
    assert session.tenant_id is None and session.support_reason is None and session.role is None
    assert panel.get("/painel").headers["location"] == "/painel/escolher"
    async with tenant_session(app_sessions, team.tenant_id) as db:
        event = await db.scalar(select(AuditLog).where(AuditLog.event_type == "support_ended"))
    assert event is not None and event.payload["reason"] == "incidente"
    # Voltar exige outro motivo; sem motivo, recusa.
    assert panel.post("/painel/escolher", target).status_code == 400
    again = panel.post("/operador/encerrar-suporte")  # nada a encerrar: só volta
    assert again.headers["location"] == "/operador"
    async with tenant_session(app_sessions, team.tenant_id) as db:
        events = list(await db.scalars(
            select(AuditLog).where(AuditLog.event_type == "support_ended")))  # fmt: skip
    assert len(events) == 1


async def test_members_cannot_end_support_or_see_the_banner(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    assert 'class="faixa-suporte"' not in panel.get("/painel").text
    assert panel.post("/operador/encerrar-suporte").status_code == 403
    assert panel.get("/painel").status_code == 200  # a sessão do gestor continua intacta


async def test_paused_assistant_shows_in_context(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    assert "Assistente atendendo" in _lateral(panel.get("/painel").text)
    panel.post("/painel/pausa", {"action": "pausar"})
    assert "Assistente pausado" in _lateral(panel.get("/painel").text)
