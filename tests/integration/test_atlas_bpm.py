"""Atlas BPM `/operador/bpm` (D134) contra o app real: RBAC, menu, CSP e Pulso sem dado pessoal.

Anônimo → 303 `/login`; gestor de imobiliária → 403 em todas as rotas (página, Pulso e
exportações); operador → 200. O menu do `/painel` nunca mostra o Atlas; o do operador mostra.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any, Final

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.rls import tenant_session
from app.models import Conversation
from app.models.enums import TenantStatus
from tests.conftest import make_settings
from tests.factories import create_tenant
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_lgpd_dossier import (
    FEED_URL,
    PII,
    _login,
    _user,
    complete_agency,
    minimal_agency,
)

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
ROUTES: Final = (
    "/operador/bpm",
    "/operador/bpm/pulso.json",
    "/operador/bpm/atlas.json",
    "/operador/bpm/atlas.md",
    "/operador/bpm/atlas-bpm-assistente-certo.html",
)


@pytest.fixture
def panel() -> Iterator[PanelClient]:
    with panel_client(make_settings(app_git_sha="atlas12345")) as client:
        yield client


@pytest.fixture
async def world(panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions) -> Any:
    suffix = uuid.uuid4().hex[:5]
    alpha = await complete_agency(app_sessions, ops_sessions, f"Atlas Alfa {suffix}", panel.clock())
    beta = await minimal_agency(app_sessions, ops_sessions, f"Atlas Beta {suffix}")
    await create_tenant(ops_sessions, f"Atlas Gama {suffix}", TenantStatus.ACTIVE)
    _, operator_email = await _user(app_sessions, operator=True)
    return alpha, beta, operator_email


async def test_anonimo_e_imobiliaria_bloqueados(panel: PanelClient, world: Any) -> None:
    alpha, beta, _ = world
    for url in ROUTES:
        response = panel.get(url)
        assert (response.status_code, response.headers["location"]) == (303, "/login"), url
    for agency in (alpha, beta):
        _login(panel, agency.gestor_email)
        for url in ROUTES:
            response = panel.get(url)
            assert response.status_code == 403, (url, response.status_code)
            assert "Atlas BPM" not in response.text and "atlas_bpm" not in response.text
        painel = panel.get("/painel").text
        assert "/operador/bpm" not in painel and "Atlas BPM" not in painel


async def test_operador_acessa_com_csp_e_menu(panel: PanelClient, world: Any) -> None:
    *_, operator_email = world
    _login(panel, operator_email)
    for url in ROUTES:
        response = panel.get(url)
        assert response.status_code == 200, (url, response.text[:300])
        assert response.headers["cache-control"] == "no-store", url
        assert "noindex" in response.headers["x-robots-tag"], url
    page = panel.get("/operador/bpm")
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert " style=" not in page.text and "<style" not in page.text
    assert "Acesso restrito · Administrador" in page.text and "atlas12345" in page.text
    for url in ROUTES[2:]:
        assert "attachment" in panel.get(url).headers["content-disposition"], url
    assert panel.get("/operador/bpm/atlas.json").json()["formato"] == "atlas-bpm-v1"
    assert 'href="/operador/bpm"' in panel.get("/operador").text  # menu restrito do operador
    assert 'href="/operador/bpm"' in panel.get("/operador/saude").text


async def test_pulso_agregado_sem_dado_pessoal(
    panel: PanelClient, world: Any, app_sessions: Sessions
) -> None:
    alpha, beta, operator_email = world
    async with tenant_session(app_sessions, alpha.tenant_id) as session:
        conversa = await session.get(Conversation, await _primeira_conversa(session))
        assert conversa is not None
        conversa.muted_until = panel.clock().replace(year=panel.clock().year + 1)
    _login(panel, operator_email)
    pulso = panel.get("/operador/bpm/pulso.json").json()
    assert pulso["disponivel"] is True
    assert pulso["imobiliarias"]["total"] >= 3
    assert pulso["conversas"]["takeover_ativo"] >= 1
    assert pulso["tabelas_force_rls"] > 0
    assert pulso["versao_app"] == "atlas12345"
    corpo = json.dumps(pulso, ensure_ascii=False)
    for body in (corpo, panel.get("/operador/bpm").text,
                 panel.get("/operador/bpm/atlas-bpm-assistente-certo.html").text):  # fmt: skip
        for leaked in (*PII, FEED_URL, alpha.name, beta.name, alpha.gestor_email,
                       str(alpha.tenant_id), "Pessoa Nominal Secreta", "@exemplo.com"):  # fmt: skip
            assert leaked not in body, leaked


async def _primeira_conversa(session: AsyncSession) -> uuid.UUID:
    from sqlalchemy import select  # noqa: PLC0415

    conversa_id = await session.scalar(select(Conversation.id).limit(1))
    assert conversa_id is not None
    return conversa_id
