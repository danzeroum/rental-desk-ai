# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Fase 7 do redesenho (D071): casca do operador, Saúde com "Entrar…", Rastreio com o motivo da
sessão de suporte (cada consulta e exportação grava a própria linha), conversa em balões e modo
apresentação na Demonstração ao Vivo.

Verificação: 2 consultas com o motivo da sessão = 2 linhas na trilha, com o motivo; exportar =
1 linha a mais. Validação: o gestor vê, em Acessos do suporte, quem consultou e por quê."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.adapters.fake_llm import FakeLLM
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.demo import seed_demo
from app.models import AppUser, AuditLog, TenantMember
from app.models.enums import MemberRole
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    NOW,
    Sessions,
    World,
    keyring,
    redis,
    setup_tenant,
)
from tests.integration.test_trace import _login_operator

pytestmark = pytest.mark.integration


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings, flush=False) as client:
        yield client


async def _accesses(app: Sessions, tenant_id: uuid.UUID, event: str) -> list[AuditLog]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(
            select(AuditLog).where(AuditLog.event_type == event).order_by(AuditLog.seq)
        ))  # fmt: skip


async def _support(panel: PanelClient, app: Sessions, ops: Sessions, keyring: Keyring) -> uuid.UUID:
    tenant_id, _ = await setup_tenant(app, ops, keyring)
    await _login_operator(panel, app)
    panel.clock.now = NOW.replace(hour=16)
    entered = panel.post(
        "/painel/escolher",
        {"tenant_id": str(tenant_id), "motivo": "incidente", "detalhe": "chamado 482"},
    )
    assert entered.status_code == 303
    return tenant_id


async def test_two_queries_with_the_session_reason_write_two_lines(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id = await _support(panel, app_sessions, ops_sessions, keyring)
    url = f"/operador/rastreio?imobiliaria={tenant_id}&periodo=7d"
    first = panel.get(url)
    assert first.status_code == 200 and "Cadeia íntegra" in first.text
    assert (
        "Motivo desta sessão de suporte: <strong>Incidente ou falha · chamado 482</strong>"
        in first.text
    )
    assert f'<option value="{tenant_id}" selected>' in first.text
    panel.get(url)
    viewed = await _accesses(app_sessions, tenant_id, "trace_viewed")
    assert len(viewed) == 2
    assert all(v.payload["reason"] == "incidente" for v in viewed)
    assert all(v.payload["reason_detail"] == "chamado 482" for v in viewed)

    # Exportar sem mandar o motivo: vale o da sessão, e grava 1 linha nova.
    exported = panel.post("/operador/rastreio/exportar", {"imobiliaria": str(tenant_id)})
    assert exported.status_code == 200
    rows = await _accesses(app_sessions, tenant_id, "trace_exported")
    assert len(rows) == 1 and rows[0].payload["reason"] == "incidente"
    assert len(await _accesses(app_sessions, tenant_id, "trace_viewed")) == 2

    # Motivo trocado só nesta consulta: a linha leva o motivo escolhido.
    chosen = panel.post(
        "/operador/rastreio", {"imobiliaria": str(tenant_id), "motivo": "auditoria"}
    )
    assert chosen.status_code == 200
    assert (await _accesses(app_sessions, tenant_id, "trace_viewed"))[-1].payload[
        "reason"
    ] == "auditoria"


async def test_session_reason_does_not_leak_to_another_agency(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    await _support(panel, app_sessions, ops_sessions, keyring)
    other, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    page = panel.get(f"/operador/rastreio?imobiliaria={other}")
    assert "motivo da consulta" in page.text and "Cadeia íntegra" not in page.text
    assert await _accesses(app_sessions, other, "trace_viewed") == []


async def test_without_support_session_the_reason_is_still_required(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    await _login_operator(panel, app_sessions)
    page = panel.get(f"/operador/rastreio?imobiliaria={tenant_id}")
    assert "motivo da consulta" in page.text and "<tbody>" not in page.text
    assert await _accesses(app_sessions, tenant_id, "trace_viewed") == []
    refused = panel.post("/operador/rastreio/exportar", {"imobiliaria": str(tenant_id)})
    assert refused.status_code == 400


async def test_manager_sees_who_queried_and_why(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    """Validação: o gestor vê, em Privacidade, aba Acessos do suporte, a consulta e o motivo."""
    tenant_id = await _support(panel, app_sessions, ops_sessions, keyring)
    panel.get(f"/operador/rastreio?imobiliaria={tenant_id}")
    user_id, email, hashed = user_with_password("gestor")
    async with global_session(app_sessions) as session:
        session.add(AppUser(id=user_id, email=email, display_name="G", password_hash=hashed))
    async with tenant_session(app_sessions, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=MemberRole.GESTOR))
    panel.post("/sair")
    panel.login(email)
    page = panel.get("/painel/acessos").text
    assert "Consultou o rastreio" in page and "Incidente ou falha" in page and "chamado 482" in page


async def test_health_page_shell_words_and_enter_dialog(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    await _login_operator(panel, app_sessions)
    page = panel.get("/operador").text
    assert '<header class="topo-operador">' in page and 'aria-current="page">Saúde</a>' in page
    busca = page.split('<form class="busca-operador"', 1)[1].split("</form>", 1)[0]
    assert 'method="post"' in busca and 'name="csrf"' in busca  # telefone nunca na URL
    assert f'href="/operador/rastreio?imobiliaria={tenant_id}"' in page
    form = page.split(f'value="{tenant_id}"', 1)[0].rsplit("<form", 1)[1]
    assert 'action="/painel/escolher"' in form and 'data-entrar="Entrar em ' in form
    for raw in ('<span class="selo ok">ok</span>', '<span class="selo erro">erro</span>'):
        assert raw not in page  # nível com palavra, não o valor cru


async def test_top_search_posts_phone_and_keeps_support_agency(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id = await _support(panel, app_sessions, ops_sessions, keyring)
    page = panel.get("/operador").text
    busca = page.split('<form class="busca-operador"', 1)[1].split("</form>", 1)[0]
    assert f'name="imobiliaria" value="{tenant_id}"' in busca
    result = panel.post(
        "/operador/rastreio", {"imobiliaria": str(tenant_id), "telefone": "11900000000"}
    )
    assert result.status_code == 200 and "Nenhum evento nesse filtro" in result.text
    assert 'value="11900000000"' in result.text  # veio no corpo do POST, não na URL


async def test_conversation_as_bubbles(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    world = World(app_sessions, redis, keyring, FakeLLM())
    await world.say(pnid, "Casa para 8 pessoas de 28/12 a 02/01")
    await _login_operator(panel, app_sessions)
    panel.clock.now = NOW.replace(hour=16)
    async with tenant_session(app_sessions, tenant_id) as session:
        conversation_id = await session.scalar(
            select(AuditLog.conversation_id).where(AuditLog.event_type == "message_received")
        )
    page = panel.get(
        f"/operador/rastreio/conversa/{conversation_id}?imobiliaria={tenant_id}&motivo=chamado"
    ).text
    assert '<section class="cartao conversa-linha">' in page
    assert (
        '<p class="fala cliente">Casa para 8 pessoas' in page
        and '<p class="fala assistente">' in page
    )
    assert '<span class="meta">' in page and "← Rastreio" in page


async def test_live_demo_presentation_mode_markup(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    demo = await seed_demo(ops_sessions, app_sessions, keyring, now=NOW)
    await _login_operator(panel, app_sessions)
    entered = panel.post(
        "/operador/simulador/entrar", {"tenant_id": str(demo.tenant_id), "motivo": "demonstracao"}
    )
    assert entered.status_code == 303
    page = panel.get(entered.headers["location"]).text
    assert 'data-apresentar aria-pressed="false"' in page
    assert 'href="/painel/configuracoes" data-so-operador>ajustar</a>' in page
    assert '<p class="marca-apresentacao">' in page and 'id="aviso-texto"' in page
