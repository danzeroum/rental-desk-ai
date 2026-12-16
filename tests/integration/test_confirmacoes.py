# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Fase 0 do redesenho: as ações perigosas pedem confirmação nomeando o alvo (painel.js lê os
data-atributos) e, sem JS, os formulários continuam funcionando como antes; Canais mostra o
aviso uma vez só."""

from __future__ import annotations

import html
import re
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.rls import global_session, tenant_session
from app.models import AppUser, Block
from app.models.enums import BlockSource
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_panel_manager import Sessions, Team, _approve_sample, team  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def _confirm_forms(page: str) -> dict[str, str]:
    """action do formulário → texto do data-confirmar."""
    forms = re.findall(r'<form method="post" action="([^"]+)"([^>]*)>', page)
    found = {}
    for action, attrs in forms:
        match = re.search(r'data-confirmar="([^"]+)"', attrs)
        if match:
            found[action] = html.unescape(match.group(1))
    return found


async def test_remove_member_asks_naming_the_person(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    forms = _confirm_forms(panel.get("/painel/equipe").text)
    assert forms[f"/painel/membros/{team.corretor_id}/remover"] == "Remover Corretor da equipe?"
    assert f"/painel/membros/{team.gestor_id}/remover" not in forms  # não remove a si mesmo
    # Sem JS: o POST direto continua valendo (o servidor é a última barreira).
    assert panel.post(f"/painel/membros/{team.corretor_id}/remover").status_code == 303


async def test_release_block_asks_naming_house_and_dates(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    _approve_sample(panel)
    code = re.findall(r"<option>(\w+)</option>", panel.get("/painel/bloqueios").text)[0]
    panel.post(
        "/painel/bloqueios", {"codigo": code, "entrada": "2026-12-28", "saida": "2027-01-02"}
    )
    async with tenant_session(app_sessions, team.tenant_id) as session:
        block = await session.scalar(select(Block).where(Block.source == BlockSource.PANEL))
    assert block is not None
    forms = _confirm_forms(panel.get("/painel/bloqueios").text)
    assert forms[f"/painel/bloqueios/{block.id}/remover"] == (
        f"Liberar {code} de 28/12/2026 a 02/01/2027?"
    )
    assert "/painel/bloqueios/confirmar" not in forms  # confirmar datas não é perigoso
    assert panel.post(f"/painel/bloqueios/{block.id}/remover").status_code == 303


async def test_pause_asks_but_resume_does_not(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    forms = _confirm_forms(panel.get("/painel").text)
    assert forms["/painel/pausa"] == "Pausar o atendimento de Imobiliária Sol?"
    assert panel.post("/painel/pausa", {"action": "pausar"}).status_code == 303
    assert "/painel/pausa" not in _confirm_forms(panel.get("/painel").text)  # retomar: 1 clique


async def test_revoke_demo_link_asks_naming_the_link(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    user_id, email, password_hash = user_with_password("op")
    async with global_session(app_sessions) as session:
        session.add(AppUser(id=user_id, email=email, display_name="Op", is_operator=True,
                            password_hash=password_hash))  # fmt: skip
    panel.login(team.gestor_email)
    _approve_sample(panel)
    panel.login(email)
    label = f"visita {uuid.uuid4().hex[:6]}"
    form = {"tenant_id": str(team.tenant_id), "label": label, "validity": "4h",
            "max_messages": "200", "mode": "cliente"}  # fmt: skip
    assert panel.post("/operador/demo", form).status_code == 200
    links = panel.run(panel.app.state.test_drive.links, user_id)
    row = next(i for i in links if i.link.label == label)
    forms = _confirm_forms(panel.get("/operador/demo").text)
    assert forms[f"/operador/demo/{row.link.id}/revogar"] == f"Revogar o link “{label}”?"


async def test_channels_shows_each_notice_once(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    token = "111111111:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    saved = panel.post("/painel/canais/telegram", {"enabled": "on", "token": token})
    assert saved.status_code == 303
    page = panel.get(saved.headers["location"]).text
    assert page.count('class="aviso ok"') == 1 and "Canal Telegram salvo." in page
    bad = panel.post("/painel/canais/telegram", {"enabled": "on", "token": "abc"})
    assert bad.status_code == 400 and bad.text.count('class="aviso erro"') == 1
    assert token not in page
