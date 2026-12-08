# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Modalidades (D052) ponta a ponta: demo de venda e locação anual, simulador do operador,
Configurações do painel e comando `set-modalities`."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select

from app.cli import CliError, set_modalities
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.demo import seed_listing_demo
from app.domain.simulation import PERSONAS
from app.models import AuditLog, Conversation, Handoff, Property, SearchResult, Tenant
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_live_simulator import Worker, _enter, _operator, _state
from tests.integration.test_pipeline import Sessions, keyring, redis  # noqa: F401 - fixtures

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
CLIENT_1, CLIENT_2, CLIENT_3 = PERSONAS


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _listing_tenant(app: Sessions, ops: Sessions) -> uuid.UUID:
    result = await seed_listing_demo(ops, app, now=NOW)
    return result.tenant_id


def _say(panel: PanelClient, phone: str, text: str) -> None:
    sent = panel.post("/operador/simulador/enviar", {"phone": phone, "text": text})
    assert sent.status_code == 200, sent.text


async def test_listing_demo_seed_is_idempotent(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    first = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    again = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    assert again.tenant_id == first.tenant_id and not again.created
    async with tenant_session(app_sessions, first.tenant_id) as session:
        tenant = await session.get(Tenant, first.tenant_id)
        assert tenant is not None and tenant.modalities == ["locacao_anual", "venda"]
        sale = await session.scalar(
            select(Property).where(
                Property.snapshot_id == tenant.active_snapshot_id, Property.code == "LT02"
            )
        )
    assert sale is not None and sale.modalities == ["venda"] and sale.max_guests is None
    assert (sale.sale_price_cents, sale.condo_fee_cents, sale.iptu_cents) == (
        125_000_000, 65_000, 32_000,
    )  # fmt: skip


async def test_simulator_sale_and_rent_without_dates(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id = await _listing_tenant(app_sessions, ops_sessions)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    for persona in PERSONAS:  # a demo é reaproveitada entre execuções: começa do zero
        assert (
            panel.post("/operador/simulador/resetar", {"phone": persona.phone}).status_code == 200
        )
    page = panel.get("/operador/simulador").text
    assert "Busca compra" in page and "Busca locação anual" in page
    assert "Agendar visita / proposta" in page and "Busca feriado" not in page
    assert '<span class="badge">Locação anual</span>' in page

    # 1. Filtro útil sem modalidade: D064 faz busca parcial imediata (sem perguntar modalidade,
    # nada de datas ou hóspedes); a resposta oferece refinar a busca.
    _say(panel, CLIENT_1.phone, "Oi! Quero uma casa de 4 quartos.")
    await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    reply = state["messages"][-1]["text"]
    assert "Encontrei estas opções" in reply and "Me diz se prefere" in reply
    assert "datas" not in reply and "locação anual ou compra?" not in reply
    facts = {f["label"]: f["value"] for f in state["facts"]}
    assert facts["Modalidade"] == "Locação anual" and facts["Quartos (mín.)"] == "4"
    assert "Entrada" not in facts and "Hóspedes" not in facts
    assert "sem pedir datas" in state["decision"]["explanation"]

    # 2. Compra: busca na hora, com o valor de venda do cadastro.
    _say(panel, CLIENT_1.phone, "quero comprar")
    await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    assert "Valor de venda: R$ 1.250.000,00" in state["messages"][-1]["text"]
    assert {f["label"]: f["value"] for f in state["facts"]}["Modalidade"] == "Venda"
    cards = state["search"]["properties"]
    assert [c["code"] for c in cards] == ["LT02", "LT06"]
    assert cards[0]["price_label"] == (
        "Venda: R$ 1.250.000,00 · Cond. R$ 650,00 · IPTU R$ 320,00/mês"
    )
    assert all(c["capacity_label"] is None for c in cards)
    raw = panel.get("/operador/simulador/estado", params={"phone": CLIENT_1.phone}).text
    assert "undefined" not in raw and "null pessoas" not in raw
    assert state["search"]["criteria"].startswith("Venda · Casa · 4+ quartos")
    async with tenant_session(app_sessions, tenant_id) as session:
        stored = await session.scalar(select(SearchResult).order_by(SearchResult.created_at.desc()))
    assert stored is not None and stored.query["modality"] == "venda"
    assert stored.results[0] == {"code": "LT02", "price_cents": 125_000_000,
                                 "condo_fee_cents": 65_000, "iptu_cents": 32_000}  # fmt: skip

    # 3. Visita: passagem ao corretor, com o imóvel escolhido.
    _say(panel, CLIENT_1.phone, "Gostei da primeira opção. Posso agendar uma visita?")
    await worker.drain()
    (handoff,) = _state(panel, CLIENT_1.phone)["handoffs"]
    assert handoff["reason"] == "quer agendar visita" and "compra" in handoff["summary"]
    async with tenant_session(app_sessions, tenant_id) as session:
        row = await session.scalar(select(Handoff))
    assert row is not None and row.summary["casa_escolhida"] == "LT02"

    # 4. Locação anual: aluguel por mês + condomínio + IPTU.
    _say(panel, CLIENT_2.phone, "Procuro apartamento para alugar por ano, até R$ 5.000 por mês")
    await worker.drain()
    state = _state(panel, CLIENT_2.phone)
    assert "Aluguel: R$ 4.500,00 por mês" in state["messages"][-1]["text"]
    prices = [c["price_label"] for c in state["search"]["properties"]]
    # Com valor: do mais próximo de R$ 5.000 para baixo (D053).
    assert prices == ["Aluguel: R$ 4.500,00/mês · Cond. R$ 900,00 · IPTU R$ 150,00/mês",
                      "Aluguel: R$ 2.100,00/mês · Cond. R$ 450,00 · IPTU R$ 60,00/mês"]  # fmt: skip
    assert all(c["capacity_label"] is None for c in state["search"]["properties"])

    assert worker.gateway.sent == []


async def test_refused_season_is_shown_as_requested(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id = await _listing_tenant(app_sessions, ops_sessions)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    assert panel.post("/operador/simulador/resetar", {"phone": CLIENT_3.phone}).status_code == 200
    # Temporada numa imobiliária que não faz: recusa educada, sem passagem.
    _say(panel, CLIENT_3.phone, "Quero casa para o Réveillon para 6 pessoas")
    await worker.drain()
    state = _state(panel, CLIENT_3.phone)
    assert "não temos opções de aluguel por temporada" in state["messages"][-1]["text"]
    assert state["handoffs"] == [] and state["decision"]["action"] == (
        "Informar o que a imobiliária atende"
    )
    # O resumo mostra o que o cliente pediu, como a linha do tempo (não "A definir").
    facts = {f["label"]: f["value"] for f in state["facts"]}
    assert facts["Modalidade"] == "Temporada (não atendida)"
    assert worker.gateway.sent == []


async def _settings_changes(app: Sessions, tenant_id: uuid.UUID) -> int:
    async with tenant_session(app, tenant_id) as session:
        count = await session.scalar(
            select(func.count()).select_from(AuditLog)
            .where(AuditLog.event_type == "settings_changed")
        )  # fmt: skip
    return int(count or 0)


async def test_settings_change_modalities_and_keep_at_least_one(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await _listing_tenant(app_sessions, ops_sessions)
    _enter(panel, await _operator(app_sessions), tenant_id)
    page = panel.get("/painel/configuracoes/horario").text
    assert 'name="modalidades" value="venda" checked' in page
    assert 'name="modalidades" value="temporada" >' in page
    before = await _settings_changes(app_sessions, tenant_id)
    empty = panel.post("/painel/configuracoes/modalidades", {})
    assert empty.status_code == 400 and "ao menos uma modalidade" in empty.text
    saved = panel.http.post(
        "/painel/configuracoes/modalidades",
        data={"csrf": panel.csrf(), "modalidades": ["venda", "temporada"]},
        follow_redirects=False,
    )
    assert saved.status_code == 303
    async with tenant_session(app_sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
    assert tenant is not None and tenant.modalities == ["temporada", "venda"]
    assert await _settings_changes(app_sessions, tenant_id) == before + 1
    page = panel.get("/operador/simulador").text
    assert "Pedido sem modalidade" in page and "Busca feriado" in page and "Busca compra" in page
    panel.post("/painel/configuracoes/modalidades", {"modalidades": "venda"})
    async with tenant_session(app_sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
    assert tenant is not None and tenant.modalities == ["venda"]


async def test_cli_sets_modalities_by_slug(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    result = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    service: Any = panel.app.state.auth
    out = panel.run(set_modalities, service, result.slug, "venda,locacao_anual")
    assert out == f"Modalidades de {result.slug}: Locação anual, Venda."
    panel.run(set_modalities, service, result.slug, "temporada")
    async with tenant_session(app_sessions, result.tenant_id) as session:
        tenant = await session.get(Tenant, result.tenant_id)
    assert tenant is not None and tenant.modalities == ["temporada"]
    for slug, raw in ((result.slug, "aluguel"), (result.slug, " "), ("nao-existe", "venda")):
        with pytest.raises(CliError):
            panel.run(set_modalities, service, slug, raw)
    panel.run(set_modalities, service, result.slug, "locacao_anual,venda")  # volta ao padrão


async def test_cheapest_rent_out_of_scope_and_clean_payload(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    """D055 no simulador: "mais barato" busca ordenado por preço; sorvete não vai ao corretor nem
    vira venda; HTML e JSON sem undefined/null e com título comercial e versão do JS."""
    tenant_id = await _listing_tenant(app_sessions, ops_sessions)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    for persona in PERSONAS:
        panel.post("/operador/simulador/resetar", {"phone": persona.phone})

    page = panel.get("/operador/simulador").text
    assert "<title>Atendimento WhatsApp ao Vivo · Imobiliária Demo Litoral" in page
    assert "Simulador WhatsApp" not in page and "undefined" not in page
    version = re.search(r'data-versao="([^"]+)"', page)
    assert version and version.group(1).startswith("/static/simulador.js?v=")

    # D079: "aluguel" já é locação anual (nunca venda), ordenada por preço, na 1ª resposta.
    _say(panel, CLIENT_1.phone, "Qual é o aluguel mais barato de casa?")
    await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    facts = {f["label"]: f["value"] for f in state["facts"]}
    assert facts["Modalidade"] == "Locação anual"
    assert facts["Ordem"] == "mais barato primeiro" and state["handoffs"] == []
    _say(panel, CLIENT_1.phone, "locação anual")
    await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    assert [c["code"] for c in state["search"]["properties"]] == ["LT08", "LT04", "LT06"]
    assert "mais barato primeiro" in state["search"]["criteria"]
    assert state["asset"] == version.group(1)  # a aba sabe se o JS do servidor mudou

    raw = panel.get("/operador/simulador/estado", params={"phone": CLIENT_1.phone}).text
    for leftover in ("undefined", "Total undefined", "null pessoas", '"price":', '"total"'):
        assert leftover not in raw
    cards = state["search"]["properties"]
    assert all(c["price_label"].startswith("Aluguel: R$") for c in cards)
    assert all(c["capacity_label"] is None for c in cards)

    _say(panel, CLIENT_2.phone, "quero comprar sorvete de chocolate")
    await worker.drain()
    state = _state(panel, CLIENT_2.phone)
    assert "só assuntos de imóveis" in state["messages"][-1]["text"]
    assert state["handoffs"] == []
    assert state["decision"]["action"] == "Informar o escopo do atendimento"
    facts = {f["label"]: f["value"] for f in state["facts"]}
    assert facts["Modalidade"] == "A definir"  # "comprar" não virou venda
    assert worker.gateway.sent == []


async def test_session_memory_resume_after_lateral_questions(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    """D056 no simulador: busca → FGTS (corretor) → sorvete (trava) → visita "no primeiro"
    resolve a opção 1 da lista vigente; o imóvel em foco aparece no bloco 1 e na linha do tempo."""
    tenant_id = await _listing_tenant(app_sessions, ops_sessions)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    assert panel.post("/operador/simulador/resetar", {"phone": CLIENT_1.phone}).status_code == 200

    _say(panel, CLIENT_1.phone, "quero comprar casa")
    await worker.drain()
    first = _state(panel, CLIENT_1.phone)["search"]["properties"][0]["code"]
    for text in ("aceita FGTS?", "quero comprar sorvete de chocolate"):
        _say(panel, CLIENT_1.phone, text)
        await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    assert state["search"]["properties"][0]["code"] == first  # lista vigente intacta
    _say(panel, CLIENT_1.phone, "quero agendar visita no primeiro")
    await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    reasons = [h["reason"] for h in state["handoffs"]]
    assert reasons == ["quer agendar visita", "quer fazer proposta ou financiamento"]
    assert f"escolheu {first}" in state["handoffs"][0]["summary"]
    facts = {f["label"]: f["value"] for f in state["facts"]}
    assert facts["Imóvel em foco"] == first
    assert any(f"Imóvel em foco: {first}" in d for e in state["timeline"] for d in e["details"])
    async with tenant_session(app_sessions, tenant_id) as session:
        conversation = await session.scalar(
            select(Conversation).order_by(Conversation.created_at.desc())
        )
    assert conversation is not None
    assert conversation.state_json["active_listing_code"] == first
    assert conversation.state_json["presented_listings"][0] == first

    _say(panel, CLIENT_1.phone, "quero agendar visita no AP0895-NOWX")
    await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    assert state["messages"][-1]["text"].startswith("Não localizei essa referência")
    assert len(state["handoffs"]) == 2  # nenhuma passagem nova
    raw = panel.get("/operador/simulador/estado", params={"phone": CLIENT_1.phone}).text
    assert (
        "undefined" not in raw and "Simulador WhatsApp" not in panel.get("/operador/simulador").text
    )


async def test_sale_then_rent_resolves_annual_rent_with_clean_filters(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    """D079 (Telegram, Rita Imóveis): depois de uma busca de venda "até 800 mil", "os imovei
    mais barato para alugar" (com erros de digitação) resolvia venda e listava imóveis à venda.
    Agora resolve locação anual, sem o teto de venda, ordenada pelo menor preço."""
    tenant_id = await _listing_tenant(app_sessions, ops_sessions)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    panel.post("/operador/simulador/resetar", {"phone": CLIENT_3.phone})

    _say(panel, CLIENT_3.phone, "quero comprar casa até 800 mil")
    await worker.drain()
    _say(panel, CLIENT_3.phone, "ola quais ão os imovei mais barato para alugar em bertioga?")
    await worker.drain()
    state = _state(panel, CLIENT_3.phone)
    facts = {f["label"]: f["value"] for f in state["facts"]}
    assert facts["Modalidade"] == "Locação anual"
    cards = state["search"]["properties"]
    assert cards and all(c["price_label"].startswith("Aluguel: R$") for c in cards)
    assert "Valor de venda" not in state["messages"][-1]["text"]
    assert "800" not in state["search"]["criteria"]
    assert "mais barato primeiro" in state["search"]["criteria"]
