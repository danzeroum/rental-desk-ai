# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""D058 ponta a ponta: perfil institucional no painel, na CLI e na resposta do simulador."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select

from app.cli import CliError, set_institutional_profile
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.demo import DEMO_PROFILE, seed_listing_demo
from app.domain.simulation import PERSONAS
from app.models import AuditLog, Property, Tenant
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_live_simulator import Worker, _enter, _operator, _state
from tests.integration.test_pipeline import Sessions, keyring, redis  # noqa: F401 - fixtures
from tests.unit.domain.test_guardrails import ScriptedLLM

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
ADDRESS = "Av. Anchieta, 1450 - Centro, Bertioga - SP"
HOURS = "Segunda a sábado, das 9h às 18h"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _profile(app: Sessions, tenant_id: uuid.UUID) -> dict[str, Any]:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
    assert tenant is not None
    return dict(tenant.institutional_profile)


async def _changes(app: Sessions, tenant_id: uuid.UUID) -> int:
    async with tenant_session(app, tenant_id) as session:
        count = await session.scalar(
            select(func.count()).select_from(AuditLog)
            .where(AuditLog.event_type == "settings_changed")
        )  # fmt: skip
    return int(count or 0)


async def test_seed_sets_demo_profile_without_invented_address(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    profile = await _profile(app_sessions, demo.tenant_id)
    assert profile == DEMO_PROFILE and "office_address" not in profile


async def test_cli_profile_is_idempotent_and_partial(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    service: Any = panel.app.state.auth
    changes = {"office_address": ADDRESS, "business_hours": HOURS}
    out = panel.run(set_institutional_profile, service, demo.slug, changes)
    assert f"Endereço: {ADDRESS}" in out and "CRECI: —" in out
    before = await _changes(app_sessions, demo.tenant_id)
    panel.run(set_institutional_profile, service, demo.slug, changes)  # de novo: nada muda
    assert await _changes(app_sessions, demo.tenant_id) == before
    profile = await _profile(app_sessions, demo.tenant_id)
    assert profile["office_address"] == ADDRESS
    assert profile["service_region"] == DEMO_PROFILE["service_region"]  # campo não informado fica
    panel.run(set_institutional_profile, service, demo.slug, {"office_address": ""})
    assert "office_address" not in await _profile(app_sessions, demo.tenant_id)
    for slug, bad in ((demo.slug, {}), (demo.slug, {"creci": "x" * 201}),
                      ("nao-existe", {"creci": "1"})):  # fmt: skip
        with pytest.raises(CliError):
            panel.run(set_institutional_profile, service, slug, bad)
    await seed_listing_demo(ops_sessions, app_sessions, now=NOW)  # volta ao perfil da demo


async def test_panel_saves_profile_and_simulator_answers_with_it(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    _enter(panel, await _operator(app_sessions), demo.tenant_id)
    page = panel.get("/painel/configuracoes/perfil").text
    assert "Perfil da imobiliária" in page and 'name="office_address" value=""' in page
    long = panel.post("/painel/configuracoes/perfil", {"office_address": "x" * 201})
    assert long.status_code == 400 and "até 200 caracteres" in long.text
    before = await _changes(app_sessions, demo.tenant_id)
    saved = panel.post(
        "/painel/configuracoes/perfil",
        {"office_address": ADDRESS, "business_hours": HOURS, "creci": "J-00000 (exemplo)"},
    )
    assert saved.status_code in (200, 303)
    profile = await _profile(app_sessions, demo.tenant_id)
    assert profile == {"office_address": ADDRESS, "business_hours": HOURS,
                       "creci": "J-00000 (exemplo)"}  # fmt: skip
    assert await _changes(app_sessions, demo.tenant_id) == before + 1

    client = PERSONAS[0]
    panel.post("/operador/simulador/resetar", {"phone": client.phone})
    sent = panel.post(
        "/operador/simulador/enviar",
        {"phone": client.phone,
         "text": "Qual o horário de atendimento e onde fica a imobiliária?"},
    )  # fmt: skip
    assert sent.status_code == 200
    await Worker(app_sessions, redis, keyring).drain()
    state = _state(panel, client.phone)
    answer = state["messages"][-1]["text"]
    assert f"Endereço: {ADDRESS}." in answer and f"Horário de atendimento: {HOURS}." in answer
    assert state["handoffs"] == []
    await seed_listing_demo(ops_sessions, app_sessions, now=NOW)


RITA = {
    "office_address": "Rua Exemplo, 100 - Centro, Bertioga - SP",
    "business_hours": HOURS,
    "creci": "025411J",
    "service_region": "Bertioga - SP: Albatróz, Centro, Maitinga, Rio da Praia",
}


async def test_apartment_in_bertioga_searches_even_if_ai_says_institutional(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    """D059 no worker de verdade: o qwen classificou como institucional (cidade = região
    atendida); a guarda roda a busca e as perguntas cadastrais seguem respondidas pelo perfil."""
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    service: Any = panel.app.state.auth
    panel.run(set_institutional_profile, service, demo.slug, dict(RITA))
    _enter(panel, await _operator(app_sessions), demo.tenant_id)
    client = PERSONAS[1]
    panel.post("/operador/simulador/resetar", {"phone": client.phone})
    qwen = ScriptedLLM("info", "venda", property_type="apartamento", neighborhood="Bertioga")
    worker = Worker(app_sessions, redis, keyring, qwen)
    text = "Quero comprar um apartamento em Bertioga"
    panel.post("/operador/simulador/enviar", {"phone": client.phone, "text": text})
    await worker.drain()
    state = _state(panel, client.phone)
    assert "confirmo com a equipe" not in state["messages"][-1]["text"]
    assert state["search"]["properties"] and state["handoffs"] == []
    async with tenant_session(app_sessions, demo.tenant_id) as session:
        props = {p.code: p for p in await session.scalars(select(Property))}
    assert all(props[c["code"]].property_type == "apartamento"
               for c in state["search"]["properties"])  # fmt: skip

    info = Worker(app_sessions, redis, keyring, ScriptedLLM("info"))
    for text, expected in (
        ("Onde fica a imobiliária, qual o CRECI e o horário de atendimento?", "CRECI: 025411J."),
        ("Vocês atendem em Bertioga?", "Região atendida: Bertioga - SP: Albatróz"),
    ):
        panel.post("/operador/simulador/enviar", {"phone": client.phone, "text": text})
        await info.drain()
        state = _state(panel, client.phone)
        assert expected in state["messages"][-1]["text"] and state["handoffs"] == []
    await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
