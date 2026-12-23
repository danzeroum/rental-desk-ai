# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""`convert-demo-listings` (D053): catálogo legado de temporada vira venda/locação anual numa
imobiliária de demonstração, e o simulador busca nele de verdade."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from app.cli import CliError, convert_listings
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.demo import load_catalog
from app.domain.catalog import PropertyData
from app.domain.listing import margin_ceiling
from app.domain.simulation import PERSONAS
from app.importer.model import RateData, WorkbookData
from app.models import AuditLog, DataSnapshot, Property, Tenant
from app.onboarding import create_tenant
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_live_simulator import Worker, _enter, _operator, _state
from tests.integration.test_pipeline import Sessions, keyring, redis  # noqa: F401 - fixtures

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
CLIENT_1, CLIENT_2, CLIENT_3 = PERSONAS
BUDGET = 80_000_000


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def legacy_catalog() -> WorkbookData:
    """Como o da Rodrigues: só temporada, com diárias; apartamentos em Maitinga e casas com
    piscina e churrasqueira em Indaiá."""
    props, rates = [], []
    for i in range(30):
        flat = i % 2 == 0
        code = f"RD{i:03d}"
        props.append(PropertyData(
            code=code, title=f"{'Apartamento' if flat else 'Casa'} Bertioga {i}",
            neighborhood="Maitinga" if flat else "Indaiá", photos_url=None,
            max_guests=6 if flat else 10, bedrooms=2 if flat else 4, suites=1, bathrooms=2,
            parking_spots=1, has_pool=True, accepts_pets=None, allows_parties=None,
            ac_in_bedrooms=None, has_wifi=True, has_barbecue=True, beach_distance_m=300,
            public_notes=None,
        ))  # fmt: skip
        daily = (150 + 5 * i) * 100 if flat else (450 + 10 * i) * 100
        rates.append(RateData(code, date(2026, 11, 1), date(2027, 4, 1), daily, 2, None, None,
                              False, 0))  # fmt: skip
    return WorkbookData(properties=props, rates=rates, rules={"caução": "uma diária"})


async def _demo_tenant(
    app: Sessions, ops: Sessions, *, is_demo: bool = True
) -> tuple[uuid.UUID, str]:
    email = f"gestor-{uuid.uuid4().hex[:8]}@exemplo.com"
    new = await create_tenant(
        ops, app, name=f"Demo Legado {uuid.uuid4().hex[:6]}", gestor_email=email,
        gestor_name="G", is_demo=is_demo,
    )  # fmt: skip
    await load_catalog(app, new.tenant_id, email, legacy_catalog(), now=NOW, file_name="x.xlsx")
    async with tenant_session(app, new.tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == new.tenant_id)
            .values(modalities=["locacao_anual", "venda"])
        )  # fmt: skip
    return new.tenant_id, new.slug


async def _active(app: Sessions, tenant_id: uuid.UUID) -> tuple[int, list[Property]]:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        snapshot = await session.get(DataSnapshot, tenant.active_snapshot_id)
        assert snapshot is not None
        props = list(await session.scalars(
            select(Property).where(Property.snapshot_id == snapshot.id).order_by(Property.code)
        ))  # fmt: skip
        return snapshot.version, props


async def test_dry_run_then_convert_then_nothing_left(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, slug = await _demo_tenant(app_sessions, ops_sessions)
    service: Any = panel.app.state.auth
    version, _ = await _active(app_sessions, tenant_id)

    dry = panel.run(lambda: convert_listings(service, slug, "hybrid", dry_run=True, now=NOW))
    lines = dry.splitlines()
    assert lines[0] == f"{slug}: 30 de 30 imóveis seriam convertidos (ensaio, nada gravado)."
    assert lines[1] == "Exemplos:" and len(lines) == 5 and "venda R$" in lines[2]
    assert (await _active(app_sessions, tenant_id))[0] == version  # nada gravado

    done = panel.run(lambda: convert_listings(service, slug, "hybrid", dry_run=False, now=NOW))
    assert done.startswith(f"{slug}: 30 de 30 imóveis convertidos: planilha versão {version + 1}")
    new_version, props = await _active(app_sessions, tenant_id)
    assert new_version == version + 1
    assert all("temporada" not in p.modalities for p in props)
    assert {tuple(p.modalities) for p in props} == {
        ("venda",), ("locacao_anual",), ("locacao_anual", "venda"),
    }  # fmt: skip
    # N+1 (zero-estimativa): preco de aluguel/venda segue sintetico;
    # encargos apenas quando existem na fonte.
    assert all(p.sale_price_cents and p.monthly_rent_cents for p in props)
    flats = [p for p in props if p.property_type == "apartamento"]
    assert len(flats) == 15
    async with tenant_session(app_sessions, tenant_id) as session:
        approvals = await session.scalar(
            select(func.count()).select_from(AuditLog)
            .where(AuditLog.event_type == "snapshot_approved")
        )  # fmt: skip
        tenant = await session.get(Tenant, tenant_id)
    assert approvals == 2  # a importação legada e a conversão, ambas na trilha
    assert tenant is not None and tenant.status == "active"

    again = panel.run(lambda: convert_listings(service, slug, "hybrid", dry_run=False, now=NOW))
    assert again == f"{slug}: nada a converter (30 imóveis já têm venda ou locação anual)."
    assert (await _active(app_sessions, tenant_id))[0] == new_version


async def test_refuses_real_agency_and_unknown_slug(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, slug = await _demo_tenant(app_sessions, ops_sessions, is_demo=False)
    service: Any = panel.app.state.auth
    version, _ = await _active(app_sessions, tenant_id)
    with pytest.raises(CliError, match="não é imobiliária de demonstração"):
        panel.run(lambda: convert_listings(service, slug, "sale", dry_run=False, now=NOW))
    with pytest.raises(CliError, match="não encontrada"):
        panel.run(lambda: convert_listings(service, "nao-existe", "sale", dry_run=True, now=NOW))
    assert (await _active(app_sessions, tenant_id))[0] == version  # catálogo real intacto


def _say(panel: PanelClient, phone: str, text: str) -> None:
    sent = panel.post("/operador/simulador/enviar", {"phone": phone, "text": text})
    assert sent.status_code == 200, sent.text


async def test_simulator_four_scenarios_on_converted_catalog(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, slug = await _demo_tenant(app_sessions, ops_sessions)
    service: Any = panel.app.state.auth
    panel.run(lambda: convert_listings(service, slug, "hybrid", dry_run=False, now=NOW))
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)

    # 1. Filtro útil (casa, 4 quartos) sem modalidade: D064 faz busca parcial imediata
    # (locação anual implícita), sem perguntar modalidade nem datas.
    _say(panel, CLIENT_1.phone, "Oi! Quero uma casa de 4 quartos")
    await worker.drain()
    reply = _state(panel, CLIENT_1.phone)["messages"][-1]["text"]
    assert "Encontrei estas opções" in reply and "Aluguel: R$" in reply
    assert "datas" not in reply and "locação anual ou compra?" not in reply

    # 2. Compra com valor: do mais próximo de 800 mil para baixo, depois até +10%.
    _say(panel, CLIENT_2.phone, "Quero comprar apartamento em Maitinga até 800 mil")
    await worker.drain()
    state = _state(panel, CLIENT_2.phone)
    _, props = await _active(app_sessions, tenant_id)
    eligible = sorted(
        (p.sale_price_cents or 0 for p in props
         if "venda" in p.modalities and p.property_type == "apartamento"
         and (p.sale_price_cents or 0) <= margin_ceiling(BUDGET)),
        key=lambda price: (price > BUDGET, abs(BUDGET - price)),
    )[:3]  # fmt: skip
    assert eligible, "o catálogo convertido precisa ter apartamentos à venda perto de 800 mil"
    cards = state["search"]["properties"]
    assert [c["code"][:2] for c in cards] == ["RD"] * len(eligible)
    shown = [int(c["price_label"].split(" ·")[0].removeprefix("Venda: R$ ").replace(".", "")
                 .split(",")[0])
             for c in cards]  # fmt: skip
    assert [p * 100 for p in shown] == eligible
    etiqueta_esperada = "Cond. Não informado"
    assert all(etiqueta_esperada in c["price_label"] for c in cards)
    assert all("IPTU Não informado" in c["price_label"] for c in cards)
    text = state["messages"][-1]["text"]
    assert text.count("Valor de venda: R$") == len(eligible)
    assert "Condomínio: Não informado" in text and "IPTU: Não informado" in text
    assert "datas" not in text
    assert state["search"]["criteria"].startswith("Venda · Apartamento · Maitinga")

    # 2b. "em Bertioga" é a cidade, não um bairro: busca em todos os bairros.
    _say(panel, CLIENT_1.phone, "Quero comprar uma casa de 4 quartos em Bertioga")
    await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    assert state["search"]["properties"], "Bertioga não pode zerar a busca"
    assert {c["neighborhood"] for c in state["search"]["properties"]} == {"Indaiá"}
    assert {f["label"]: f["value"] for f in state["facts"]}["Bairro"] == "Todos (Bertioga)"
    assert "Venda · Casa · Todos (Bertioga) · 4+ quartos" in state["search"]["criteria"]

    # 3. Locação anual com piscina e churrasqueira: aluguel mensal, sem datas.
    _say(panel, CLIENT_3.phone, "Procuro casa para alugar por ano com piscina e churrasqueira")
    await worker.drain()
    state = _state(panel, CLIENT_3.phone)
    text = state["messages"][-1]["text"]
    assert "Aluguel: R$" in text and "por mês" in text and "Para quais datas" not in text
    assert all(c["price_label"].startswith("Aluguel: R$") for c in state["search"]["properties"])
    assert {f["label"]: f["value"] for f in state["facts"]}["Modalidade"] == "Locação anual"

    # 4. Visita e financiamento com FGTS: passagem ao corretor no painel direito.
    _say(panel, CLIENT_2.phone,
         "Quero agendar visita nesse primeiro imóvel e simular financiamento com FGTS")  # fmt: skip
    await worker.drain()
    (handoff,) = _state(panel, CLIENT_2.phone)["handoffs"]
    assert handoff["reason"] == "quer agendar visita" and handoff["can_assume"]
    assert worker.gateway.sent == []
