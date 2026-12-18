"""Cockpit do operador `/operador/saude` (D122) contra o banco real e as rotas.

Fidelidade (semáforo e campos contra as tabelas), 0 imobiliárias → 200, RBAC (anônimo → 303
`/login`, gestor → 403, operador → 200) e zero dado pessoal, endereço D101 e URL de feed.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any, Final

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.config import Settings
from app.core.rls import tenant_session
from app.domain import metering
from app.domain import operator_health as oh
from app.models import DataSnapshot, DecisionLedger, Message, Property, Tenant
from app.models.enums import SnapshotSource, SnapshotStatus, TenantStatus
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
ROUTES: Final = ("/operador/saude", "/operador/saude.json")
PRIVATE_ADDRESS: Final = ("Rua Privada D101, 999", "11260-999")
GIT_SHA: Final = "c0ffee1234"
SHEET_URL: Final = "https://planilha-cockpit.example.org/pub?token=segredo-cockpit"
"""Na trilha (append-only): URL própria, para não sujar a varredura de `test_provision_demo`."""


@pytest.fixture
def panel() -> Iterator[PanelClient]:
    with panel_client(make_settings(app_git_sha=GIT_SHA)) as client:
        yield client


async def _shape_alpha(app: Sessions, ops: Sessions, tenant_id: uuid.UUID, now: Any) -> None:
    """Rascunho de 8 dias, catálogo aprovado há 100 dias, entrega falha há 1 h, endereço D101,
    falha de planilha na trilha."""
    async with ops() as session, session.begin():
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        await session.execute(
            update(DataSnapshot).where(DataSnapshot.id == tenant.active_snapshot_id)
            .values(approved_at=now - timedelta(days=100))
        )  # fmt: skip
        session.add(
            DataSnapshot(tenant_id=tenant_id, version=2, source=SnapshotSource.UPLOAD,
                         status=SnapshotStatus.DRAFT, content_hash="d" * 64,
                         file_name=FEED_URL, created_at=now - timedelta(days=8))
        )  # fmt: skip
        await session.execute(
            update(Property).where(Property.snapshot_id == tenant.active_snapshot_id)
            .values(address=PRIVATE_ADDRESS[0], postal_code=PRIVATE_ADDRESS[1])
        )  # fmt: skip
        message_id = await session.scalar(
            select(Message.id).where(Message.tenant_id == tenant_id).limit(1)
        )
        await session.execute(
            update(Message).where(Message.id == message_id)
            .values(delivery_status="failed", delivery_status_at=now - timedelta(hours=1))
        )  # fmt: skip
    async with tenant_session(app, tenant_id) as session:
        await append_audit(session, tenant_id=tenant_id, event_type="sheet_sync_failing",
                           payload={"failures": 3, "url": SHEET_URL})  # fmt: skip


@pytest.fixture
async def world(panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions) -> Any:
    now = panel.clock()
    suffix = uuid.uuid4().hex[:5]
    alpha = await complete_agency(app_sessions, ops_sessions, f"Cockpit Alfa {suffix}", now)
    await _shape_alpha(app_sessions, ops_sessions, alpha.tenant_id, now)
    beta = await minimal_agency(app_sessions, ops_sessions, f"Cockpit Beta {suffix}")
    gamma = await create_tenant(ops_sessions, f"Cockpit Gama {suffix}", TenantStatus.ACTIVE)
    _, operator_email = await _user(app_sessions, operator=True)
    return alpha, beta, gamma, operator_email


def _by_id(data: dict[str, Any], tenant_id: uuid.UUID) -> dict[str, Any]:
    return next(t for t in data["tenants"] if t["id"] == str(tenant_id))


async def test_fidelity_against_the_tables(panel: PanelClient, world: Any) -> None:
    alpha, beta, gamma, operator_email = world
    _login(panel, operator_email)
    response = panel.get("/operador/saude.json")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["formato"] == "operador-saude/1"
    assert data["janelas"] == {
        "erros_recentes_horas": 24, "rascunho_pendente_dias": 7, "catalogo_antigo_dias": 90,
        "consumo": metering.windows(),
    }  # fmt: skip
    g = data["global"]
    assert g["postgres"]["ok"] is True and isinstance(g["postgres"]["latencia_ms"], int)
    assert g["redis"]["ok"] is True and g["versao_git"] == GIT_SHA
    assert g["erros_importacao_24h"] >= 1 and g["test_drive_links_ativos"] >= 1
    assert sum(g["imobiliarias_por_situacao"].values()) == len(data["tenants"])

    a = _by_id(data, alpha.tenant_id)
    assert a["semaforo"] == "vermelho"
    assert a["motivos"] == [oh.REASON_RECENT_ERROR, oh.REASON_DRAFT, oh.REASON_STALE]
    assert a["catalogo"]["versao"] == 1
    assert a["catalogo"]["hash_curto"] == alpha.catalog_hash[:12]
    assert a["catalogo"]["idade_aprovacao_dias"] == 100.0
    assert a["rascunho_pendente"] == {"existe": True, "idade_dias": 8.0}
    assert a["demos"] == {"ativos": 1, "total": 1}
    assert a["ultima_atividade"] is not None and a["situacao"] == "active"
    assert a["links"]["dossie"] == f"/operador/imobiliarias/{alpha.tenant_id}/dossie-lgpd"

    b = _by_id(data, beta.tenant_id)
    assert (b["semaforo"], b["catalogo"], b["situacao"]) == ("verde", None, "onboarding")
    assert b["demos"] == {"ativos": 0, "total": 0} and b["ultima_atividade"] is None
    c = _by_id(data, gamma)
    assert (c["semaforo"], c["motivos"]) == ("vermelho", [oh.REASON_NO_CATALOG])

    html = panel.get("/operador/saude").text
    expected_bits = (alpha.name, beta.name, GIT_SHA, alpha.catalog_hash[:12], oh.REASON_DRAFT,
                     'href="/operador/saude"', "/operador/saude.json")  # fmt: skip
    for expected in expected_bits:
        assert expected in html, expected
    green_only = panel.get("/operador/saude?semaforo=verde").text
    assert beta.name in green_only and alpha.name not in green_only
    assert alpha.name in panel.get("/operador/saude?semaforo=qualquer").text  # cai em "todas"


async def test_no_pii_no_private_address_no_feed_url(panel: PanelClient, world: Any) -> None:
    *_, operator_email = world
    _login(panel, operator_email)
    for url in ROUTES:
        body = panel.get(url).text
        for leaked in (*PII, *PRIVATE_ADDRESS, SHEET_URL, "planilha-cockpit", "segredo-cockpit",
                       "@exemplo.com", "Pessoa Nominal Secreta"):  # fmt: skip
            assert leaked not in body, (url, leaked)


async def test_rbac(panel: PanelClient, world: Any) -> None:
    alpha, *_, operator_email = world
    for url in ROUTES:
        response = panel.get(url)
        assert (response.status_code, response.headers["location"]) == (303, "/login"), url
    _login(panel, alpha.gestor_email)
    assert all(panel.get(url).status_code == 403 for url in ROUTES)
    _login(panel, operator_email)
    assert all(panel.get(url).status_code == 200 for url in ROUTES)
    assert 'href="/operador/saude"' in panel.get("/operador").text  # link no menu


async def test_zero_tenants_is_200(
    panel: PanelClient, app_sessions: Sessions, monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    _, operator_email = await _user(app_sessions, operator=True)

    async def nothing(**_: Any) -> tuple[oh.GlobalFacts, list[oh.TenantFacts]]:
        return oh.GlobalFacts(oh.Probe(True, 1), oh.Probe(True, 1), "", 0), []

    monkeypatch.setattr("app.web.routes_cockpit.collect", nothing)
    _login(panel, operator_email)
    data = panel.get("/operador/saude.json").json()
    assert data["tenants"] == [] and data["global"]["versao_git"] == "não informado"
    page = panel.get("/operador/saude")
    assert page.status_code == 200 and "Nenhuma imobiliária cadastrada" in page.text


async def _ledger(ops: Sessions, tenant_id: uuid.UUID, now: Any) -> None:
    """20 turnos reais na janela (2 fallback = 10 %), 5 de test-drive e 3 velhos (31 dias)."""
    rows = []
    for i in range(1, 21):
        fallback = i <= 2
        rows.append(DecisionLedger(
            tenant_id=tenant_id, correlation_id=f"c{i}", created_at=now - timedelta(days=1),
            validator_outcome="fallback" if fallback else "approved",
            handoff_reason="choose" if i in {3, 4, 5} else None, llm_model="modelo-x",
            tokens_in=100, tokens_out=10, latency_ms=i * 100, property_codes=["CASA01"],
            elevated_event=fallback, elevated_details={"fallback": True} if fallback else None,
        ))  # fmt: skip
    rows += [
        DecisionLedger(tenant_id=tenant_id, correlation_id=f"d{i}", is_test_drive=True,
                       created_at=now - timedelta(hours=2), validator_outcome="skipped")
        for i in range(5)
    ]  # fmt: skip
    rows += [
        DecisionLedger(tenant_id=tenant_id, correlation_id=f"v{i}", validator_outcome="fallback",
                       created_at=now - timedelta(days=31), llm_model="modelo-velho",
                       tokens_in=999)
        for i in range(3)
    ]  # fmt: skip
    async with ops() as session, session.begin():
        session.add_all(rows)


async def test_metering_comes_from_the_decision_ledger(
    panel: PanelClient, world: Any, ops_sessions: Sessions
) -> None:
    _, beta, _, operator_email = world
    await _ledger(ops_sessions, beta.tenant_id, panel.clock())
    _login(panel, operator_email)
    data = panel.get("/operador/saude.json").json()
    b = _by_id(data, beta.tenant_id)
    assert b["consumo"]["real"] == {
        "turnos": 20, "turnos_elevados": 2, "taxa_fallback_recusa_pct": 10.0,
        "taxa_passagem_corretor_pct": 15.0, "p95_latencia_ms": 1905,
        "tokens_por_modelo": [
            {"modelo": "modelo-x", "turnos": 20, "tokens_entrada": 2000, "tokens_saida": 200}
        ],
    }  # fmt: skip
    drive = b["consumo"]["test_drive"]
    assert (drive["turnos"], drive["taxa_fallback_recusa_pct"]) == (5, 0.0)
    assert drive["tokens_por_modelo"][0]["modelo"] == metering.NO_MODEL
    assert b["consumo"]["alerta_fallback"] == "critico"
    assert (b["semaforo"], b["motivos"]) == ("vermelho", [oh.REASON_FALLBACK_CRIT])
    assert data["consumo"]["alertas_fallback"]["critico"] >= 1
    assert data["consumo"]["real"]["turnos"] >= 20
    html = panel.get("/operador/saude").text
    assert "Consumo em 30 dias" in html and "modelo-x" in html and "crítico" in html
    assert "modelo-velho" not in html  # fora da janela de 30 dias
