"""Dossiê LGPD & Governança (D120), portões 1 a 5 contra o banco real e as rotas.

1. Fidelidade (campo a campo contra as tabelas e a configuração) e degradação digna.
2. Zero dado pessoal, zero segredo e D101 (gestor e operador, HTML e JSON).
3. Lista fechada da trilha e régua regulatória (proibições e obrigações).
4. Acesso: anônimo → login, gestor fora do operador → 403, isolamento entre imobiliárias,
   operador lê A e B e recebe 404 para imobiliária inexistente.
5. Determinismo do `dossier_sha256` e A4 no pior caso (até 2 páginas, sem estouro lateral).
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.config import Settings
from app.core.rls import global_session, tenant_session
from app.domain import lgpd_dossier as d
from app.domain.privacy import default_notice, notice_hash
from app.domain.test_drive import TEST_DRIVE_PREFIX
from app.importer.service import approve_snapshot
from app.models import (
    AppUser,
    AuditLog,
    Contact,
    Conversation,
    DataSnapshot,
    DemoLink,
    DemoVisitor,
    Message,
    PrivacyNotice,
    Property,
    Tenant,
    TenantMember,
    TenantRoute,
)
from app.models.enums import (
    Direction,
    MemberRole,
    MessageKind,
    SnapshotSource,
    SnapshotStatus,
    TenantStatus,
)
from tests.conftest import make_settings
from tests.factories import create_tenant, tenant_slug
from tests.integration.panel_client import PanelClient, panel_client, user_with_password

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
ROOT: Final = Path(__file__).resolve().parents[2]
PDF_CHECK: Final = ROOT / "scripts" / "dossie_pdf_a4.mjs"

FEED_URL: Final = "https://crm.example.com/feed.xml?token=segredo999"
"""Gravada no `file_name` do snapshot (fora da `audit_log`, que é só inclusão e é varrida por
`test_provision_demo` atrás de `crm.example.com`)."""
AUDIT_URL: Final = "https://feed-dossie.example.net/vrsync.xml?token=segredo-da-trilha"
"""Plantada como chave extra no `payload` de um evento permitido da trilha."""
PII: Final = (
    "+5511988887777",
    "5511988887777",
    "Fulano Visitante Secreto",
    "quero fechar hoje",
    "mensagem simulada privada",
    "Rua Privada D101, 999",
    "11260-999",
    "https://crm.example.com/feed.xml?token=segredo999",
    "crm.example.com",
    "segredo999",
    "chave-secreta-llm",
    "chave-secreta-transcricao",
    AUDIT_URL,
    "feed-dossie.example.net",
    "segredo-da-trilha",
)
MANDATORY: Final = (
    "não constitui parecer jurídico",
    "reflete o estado aferido em",
    "reemitir após alterações",
)
PANEL_ROUTES: Final = ("/painel/dossie-lgpd", "/painel/dossie-lgpd.json")


def _operator_routes(tenant_id: uuid.UUID) -> tuple[str, str]:
    base = f"/operador/imobiliarias/{tenant_id}/dossie-lgpd"
    return base, f"{base}.json"


@pytest.fixture
def dossier_settings() -> Settings:
    return make_settings(
        llm_provider="openai_compatible", llm_base_url="https://chat.maritaca.ai/api",
        llm_model="sabia-teste", llm_api_key="chave-secreta-llm",
        whatsapp_provider="cloud_api", transcriber_provider="openai_compatible",
        transcriber_api_key="chave-secreta-transcricao", smtp_host="smtp.exemplo.com.br",
    )  # fmt: skip


@pytest.fixture
def panel(dossier_settings: Settings) -> Iterator[PanelClient]:
    with panel_client(dossier_settings) as client:
        yield client


@dataclass
class Agency:
    tenant_id: uuid.UUID
    name: str
    gestor_id: uuid.UUID
    gestor_email: str
    catalog_hash: str | None = None


async def _user(app: Sessions, *, operator: bool = False) -> tuple[uuid.UUID, str]:
    user_id, email, hashed = user_with_password("op" if operator else "gestor")
    async with global_session(app) as session:
        session.add(
            AppUser(id=user_id, email=email, display_name="Pessoa Nominal Secreta",
                    password_hash=hashed, is_operator=operator)
        )  # fmt: skip
    return user_id, email


async def _member(app: Sessions, tenant_id: uuid.UUID, role: MemberRole) -> tuple[uuid.UUID, str]:
    user_id, email = await _user(app)
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))
    return user_id, email


async def minimal_agency(app: Sessions, ops: Sessions, name: str) -> Agency:
    tenant_id = await create_tenant(ops, name, TenantStatus.ONBOARDING)
    return Agency(tenant_id, name, *await _member(app, tenant_id, MemberRole.GESTOR))


async def _approve(
    app: Sessions, agency: Agency, version: int, now: Any, file_name: str | None = None
) -> str:
    content_hash = f"{version:x}{uuid.uuid4().hex}".ljust(64, "0")[:64]
    async with tenant_session(app, agency.tenant_id, user_id=agency.gestor_id) as session:
        snapshot = DataSnapshot(
            tenant_id=agency.tenant_id, version=version, source=SnapshotSource.UPLOAD,
            status=SnapshotStatus.DRAFT, content_hash=content_hash, file_name=file_name,
        )  # fmt: skip
        session.add(snapshot)
        await session.flush()
        session.add_all([
            Property(tenant_id=agency.tenant_id, snapshot_id=snapshot.id, code="CASA01",
                     title="Casa da praia", max_guests=8, modalities=["temporada"],
                     address="Rua Privada D101, 999", postal_code="11260-999"),
            Property(tenant_id=agency.tenant_id, snapshot_id=snapshot.id, code="APTO02",
                     title="Apartamento", max_guests=4, modalities=["temporada", "venda"],
                     sale_price_cents=50_000_000),
            Property(tenant_id=agency.tenant_id, snapshot_id=snapshot.id, code="SALA03",
                     title="Sala", modalities=["locacao_anual"], monthly_rent_cents=300_000),
        ])  # fmt: skip
        await session.flush()
        await approve_snapshot(
            session, tenant_id=agency.tenant_id, snapshot_id=snapshot.id,
            user_id=agency.gestor_id, now=now,
        )  # fmt: skip
    return content_hash


async def _conversation(
    session: AsyncSession, tenant_id: uuid.UUID, notice_id: uuid.UUID, phone: str, text: str
) -> None:
    contact = Contact(
        tenant_id=tenant_id, phone_e164=phone, profile_name="Fulano Visitante Secreto"
    )
    session.add(contact)
    await session.flush()
    conversation = Conversation(
        tenant_id=tenant_id, contact_id=contact.id, privacy_notice_id=notice_id
    )
    session.add(conversation)
    await session.flush()
    session.add(
        Message(tenant_id=tenant_id, conversation_id=conversation.id, direction=Direction.INBOUND,
                kind=MessageKind.TEXT, external_id=f"wamid.{uuid.uuid4().hex}", body=text)
    )  # fmt: skip


async def complete_agency(app: Sessions, ops: Sessions, name: str, now: Any) -> Agency:
    tenant_id = await create_tenant(ops, name, TenantStatus.ACTIVE)
    agency = Agency(tenant_id, name, *await _member(app, tenant_id, MemberRole.GESTOR))
    profile = {
        "creci": "J-4321",
        "service_region": "Litoral Norte",
        "office_address": "Av. Comercial 100, sala 2",
        "contact_phone": "(12) 3333-0000",
    }
    async with ops() as session, session.begin():
        await session.execute(
            update(Tenant)
            .where(Tenant.id == tenant_id)
            .values(
                institutional_profile=profile, modalities=["temporada", "locacao_anual", "venda"]
            )
        )
    agency.catalog_hash = await _approve(app, agency, 1, now, FEED_URL)
    async with tenant_session(app, tenant_id, user_id=agency.gestor_id) as session:
        session.add(TenantRoute(channel="slug", external_id=tenant_slug(tenant_id),
                                tenant_id=tenant_id))  # fmt: skip
        content = default_notice(name)
        notice = PrivacyNotice(tenant_id=tenant_id, version=1, content=content,
                               content_hash=notice_hash(content))  # fmt: skip
        session.add(notice)
        await session.flush()
        await _conversation(session, tenant_id, notice.id, "+5511988887777", "quero fechar hoje")
        link = DemoLink(
            tenant_id=tenant_id, token_hash=uuid.uuid4().hex * 2, label="visita", mode="cliente",
            expires_at=now + timedelta(days=3), max_messages=50,
        )  # fmt: skip
        session.add(link)
        await session.flush()
        visitor = f"{TEST_DRIVE_PREFIX}{uuid.uuid4().int % 10_000:04d}"
        session.add(DemoVisitor(tenant_id=tenant_id, link_id=link.id, cookie_hash="0" * 64,
                                phone_e164=visitor))  # fmt: skip
        await _conversation(session, tenant_id, notice.id, visitor, "mensagem simulada privada")
        for event_type, payload in (
            ("vrsync_imported", {"user_id": str(agency.gestor_id), "origem": "url", "lidos": 9,
                                 "validos": 7, "excluidos": 2, "url": AUDIT_URL,
                                 "catalog_hash": "f" * 64, "extra": "segredo999"}),
            ("test_drive_created", {"link_id": str(link.id), "mode": "cliente",
                                    "max_messages": 50, "label": "Fulano Visitante Secreto"}),
            ("support_access", {"user_id": str(agency.gestor_id),
                                "detail": "Fulano Visitante Secreto"}),
            ("message_received", {"texto": "quero fechar hoje"}),
        ):  # fmt: skip
            await append_audit(session, tenant_id=tenant_id, event_type=event_type, payload=payload)
    return agency


@pytest.fixture
async def world(panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions) -> Any:
    now = panel.clock()
    a = await complete_agency(
        app_sessions, ops_sessions, f"Imobiliária Alfa {uuid.uuid4().hex[:5]}", now
    )
    b = await complete_agency(
        app_sessions, ops_sessions, f"Imobiliária Beta {uuid.uuid4().hex[:5]}", now
    )
    _, operator_email = await _user(app_sessions, operator=True)
    return a, b, operator_email  # fmt: skip


def _login(panel: PanelClient, email: str) -> None:
    panel.http.cookies.clear()
    panel.clock.advance(seconds=60)
    response = panel.login(email)
    assert response.status_code == 303, response.text


def _json(panel: PanelClient, url: str) -> dict[str, Any]:
    response = panel.get(url)
    assert response.status_code == 200, response.text
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    data: dict[str, Any] = response.json()
    return data


def _html(panel: PanelClient, url: str) -> str:
    response = panel.get(url)
    assert response.status_code == 200, response.text
    return response.text


# --- Portão 1: fidelidade e degradação digna ---------------------------------------------


async def _oracle(app: Sessions, tenant_id: uuid.UUID) -> dict[str, Any]:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None and tenant.active_snapshot_id is not None
        snapshot = await session.get(DataSnapshot, tenant.active_snapshot_id)
        assert snapshot is not None
        props = await session.scalars(
            select(Property.modalities).where(Property.snapshot_id == snapshot.id)
        )
        counts = Counter(m for mods in props for m in mods)
        notice = await session.scalar(select(PrivacyNotice).order_by(PrivacyNotice.version.desc()))
        governance = await session.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.event_type.in_(tuple(d.GOVERNANCE_EVENTS))
            )
        )  # fmt: skip
    assert notice is not None
    return {"tenant": tenant, "snapshot": snapshot, "counts": counts, "notice": notice,
            "governance": int(governance or 0)}  # fmt: skip


async def test_fidelity_complete_tenant(
    panel: PanelClient, world: Any, app_sessions: Sessions, dossier_settings: Settings
) -> None:
    a, _, operator_email = world
    oracle = await _oracle(app_sessions, a.tenant_id)
    _login(panel, a.gestor_email)
    data = _json(panel, "/painel/dossie-lgpd.json")
    html = _html(panel, "/painel/dossie-lgpd")
    ident, cat = data["identificacao"], data["governanca_catalogo"]["catalogo"]
    assert ident["nome"] == a.name and ident["creci"] == "J-4321"
    assert ident["regiao_atendida"] == "Litoral Norte"
    assert ident["endereco_escritorio"] == "Av. Comercial 100, sala 2"
    assert ident["situacao"] == d.STATUS_LABELS[oracle["tenant"].status]
    assert ident["modalidades"] == ["Temporada", "Locação anual", "Venda"]
    assert ident["aviso_privacidade_rota"] == f"/privacidade/{tenant_slug(a.tenant_id)}"
    assert cat["catalog_hash"] == oracle["snapshot"].content_hash == a.catalog_hash
    assert cat["versao"] == oracle["snapshot"].version
    assert cat["aprovado_em"] == d.local(oracle["snapshot"].approved_at)
    assert cat["aprovado_por_papel"] == "gestor"
    assert cat["imoveis_total"] == 3
    assert cat["imoveis_por_modalidade"] == {
        "Temporada": oracle["counts"]["temporada"],
        "Locação anual": oracle["counts"]["locacao_anual"],
        "Venda": oracle["counts"]["venda"],
    }
    priv = data["privacidade"]
    notice = priv["aviso_privacidade"]
    assert notice["versao"] == oracle["notice"].version
    assert notice["sha256"] == oracle["notice"].content_hash
    assert notice["texto"] == oracle["notice"].content.strip()
    # (a) subprocessadores e localização, da configuração efetiva
    subs = {s["servico"]: s for s in priv["subprocessadores"]}
    assert subs["Inteligência artificial"]["provedor"] == (
        "API compatível em chat.maritaca.ai, modelo sabia-teste"
    )
    assert subs["Mensageria WhatsApp"]["provedor"].endswith("graph.facebook.com")
    assert subs["Transcrição de áudio"]["provedor"] == (
        "API de transcrição em api.openai.com, modelo whisper-1"
    )
    assert subs["E-mail"]["provedor"] == "Servidor SMTP smtp.exemplo.com.br"
    assert subs["Notificação no app da equipe"]["provedor"] == d.NOT_CONFIGURED
    assert "Mensageria Telegram" not in subs
    assert all(s["localizacao"] == d.NOT_DECLARED for s in subs.values())
    assert priv["hospedagem"]["localizacao"] == d.NOT_DECLARED
    # (b) categorias de dados, genéricas
    assert priv["categorias_de_dados"] == list(d.DATA_CATEGORIES)
    # (c) direitos do titular: o que existe e o que é operacional
    rights = {x["direito"]: x["como"] for x in priv["direitos_do_titular"]}
    assert "Privacidade > Titulares" in rights["Acesso e exportação"]
    assert rights["Correção"] == d.UNAVAILABLE_PANEL
    retention = priv["retencao"]
    assert f"{dossier_settings.retention_days} dias" in retention["conversas"]
    assert f"{dossier_settings.media_retention_days} dias" in retention["imagens"]
    assert retention["test_drive"]["links_criados"] == 1
    assert retention["test_drive"]["links_abertos"] == 1
    events = data["trilha_governanca"]["eventos"]
    assert len(events) == oracle["governance"] == 3
    assert [e["evento"] for e in events] == [
        "Test-drive criado", "Feed VRSync importado", "Catálogo aprovado",
    ]  # fmt: skip
    assert [e["papel"] for e in events] == ["sistema", "gestor", "gestor"]
    for value in (a.name, a.catalog_hash, "J-4321", data["dossier_sha256"], notice["texto"][:40]):
        assert value in html
    _login(panel, operator_email)
    assert (
        _json(panel, _operator_routes(a.tenant_id)[1])["dossier_sha256"] == (data["dossier_sha256"])
    )


async def test_minimal_tenant_degrades_with_explicit_gaps(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    agency = await minimal_agency(app_sessions, ops_sessions, f"Nova {uuid.uuid4().hex[:6]}")
    _login(panel, agency.gestor_email)
    data = _json(panel, "/painel/dossie-lgpd.json")
    html = _html(panel, "/painel/dossie-lgpd")
    assert data["identificacao"]["creci"] == d.ONBOARDING_GAP
    assert data["identificacao"]["situacao"] == "Em implantação"
    assert data["identificacao"]["aviso_privacidade_rota"] == d.NOT_CONFIGURED
    assert data["governanca_catalogo"]["catalogo"] == {"situacao": d.NO_APPROVED_CATALOG}
    assert data["privacidade"]["aviso_privacidade"] == {"situacao": d.NOTICE_ABSENT}
    assert data["trilha_governanca"]["eventos"] == []
    for text in (d.NO_APPROVED_CATALOG, d.NO_RECORD, d.NOTICE_ABSENT, d.ONBOARDING_GAP):
        assert text in html


# --- Portões 2 e 3: zero dado pessoal, lista fechada e régua regulatória --------------------


async def test_no_pii_no_secrets_and_regulatory_ruler(panel: PanelClient, world: Any) -> None:
    a, _, operator_email = world
    _login(panel, a.gestor_email)
    bodies = [panel.get(url).text for url in PANEL_ROUTES]
    gestor_email = a.gestor_email
    _login(panel, operator_email)
    bodies += [panel.get(url).text for url in _operator_routes(a.tenant_id)]
    for body in bodies:
        for secret in (*PII, gestor_email, operator_email, "Pessoa Nominal Secreta",
                       "(12) 3333-0000"):  # fmt: skip
            assert secret not in body, secret
        assert "Acesso do suporte" not in body and "message_received" not in body
        assert d.forbidden_terms(body) == []
        lowered = body.lower()
        for phrase in MANDATORY:
            assert phrase in lowered, phrase
        assert re.search(r"reflete o estado aferido em \d{2}/\d{2}/\d{4} \d{2}:\d{2}", lowered)


# --- Portão 4: acesso e isolamento -----------------------------------------------------------


async def test_access_control_and_isolation(
    panel: PanelClient, world: Any, app_sessions: Sessions
) -> None:
    a, b, operator_email = world
    for url in (*PANEL_ROUTES, *_operator_routes(a.tenant_id)):
        response = panel.get(url)
        assert response.status_code == 303 and response.headers["location"] == "/login", url
    _login(panel, a.gestor_email)
    for url in _operator_routes(a.tenant_id):
        assert panel.get(url).status_code == 403, url
    own = [panel.get(url).text for url in PANEL_ROUTES]
    for body in own:
        assert a.name in body and b.name not in body
        assert b.catalog_hash is not None and b.catalog_hash not in body
    _, corretor_email = await _member(app_sessions, a.tenant_id, MemberRole.CORRETOR)
    _login(panel, corretor_email)
    assert all(panel.get(url).status_code == 403 for url in PANEL_ROUTES)
    _login(panel, operator_email)
    for agency, other in ((a, b), (b, a)):
        html_url, json_url = _operator_routes(agency.tenant_id)
        assert agency.name in _html(panel, html_url) and other.name not in _html(panel, html_url)
        assert _json(panel, json_url)["identificacao"]["nome"] == agency.name
    for url in _operator_routes(uuid.uuid4()):
        assert panel.get(url).status_code == 404, url
    detail = panel.get(f"/operador/imobiliarias/{a.tenant_id}").text
    assert f"/operador/imobiliarias/{a.tenant_id}/dossie-lgpd" in detail


# --- Portão 5: determinismo e A4 no pior caso ---------------------------------------------


async def test_hash_is_deterministic_and_follows_state(
    panel: PanelClient, world: Any, app_sessions: Sessions
) -> None:
    a, _, _ = world
    _login(panel, a.gestor_email)
    first = _json(panel, "/painel/dossie-lgpd.json")
    panel.clock.advance(minutes=7)
    second = _json(panel, "/painel/dossie-lgpd.json")
    assert first["gerado_em"] != second["gerado_em"]
    assert first["dossier_sha256"] == second["dossier_sha256"]
    assert first["carimbo"]["frescor"] != second["carimbo"]["frescor"]
    panel.post("/painel/pausa", {"action": "pausar"})
    paused = _json(panel, "/painel/dossie-lgpd.json")
    assert paused["governanca_catalogo"]["pausa_humana"] == "Pausado"
    assert paused["dossier_sha256"] != second["dossier_sha256"]
    await _approve(app_sessions, a, 2, panel.clock())
    approved = _json(panel, "/painel/dossie-lgpd.json")
    assert approved["governanca_catalogo"]["catalogo"]["versao"] == 2
    assert approved["dossier_sha256"] not in {paused["dossier_sha256"], second["dossier_sha256"]}


def _node_with_playwright() -> bool:
    node = shutil.which("node")
    if node is None:
        return False
    probe = subprocess.run(  # noqa: S603 - binário local, argumentos fixos
        [node, "-e", "require.resolve('playwright')"], capture_output=True, check=False
    )
    return probe.returncode == 0


def _printable(html: str) -> str:
    css = (ROOT / "app" / "web" / "static" / "painel.css").read_text()
    html = re.sub(r'<link rel="stylesheet" href="[^"]+">', f"<style>{css}</style>", html)
    return re.sub(r"<script[^>]*></script>", "", html)


async def test_worst_case_fits_two_a4_pages(
    panel: PanelClient, world: Any, app_sessions: Sessions, tmp_path: Path
) -> None:
    if not _node_with_playwright():
        pytest.skip("Chromium/Playwright (Node) indisponível: contagem de páginas A4 não aferida")
    a, _, operator_email = world
    async with tenant_session(app_sessions, a.tenant_id, user_id=a.gestor_id) as session:
        for n in range(12):
            await append_audit(
                session, tenant_id=a.tenant_id, event_type="test_drive_purged",
                payload={"link_id": str(uuid.uuid4()), "reason": "vencido", "contacts": n},
            )  # fmt: skip
    _login(panel, operator_email)
    html = _html(panel, _operator_routes(a.tenant_id)[0])
    assert html.count("Test-drive expurgado") == d.MAX_EVENTS
    page, pdf = (
        tmp_path / "dossie.html",
        Path(tempfile.gettempdir()) / f"dossie-lgpd-{a.tenant_id}.pdf",
    )
    page.write_text(_printable(html))
    result = await asyncio.to_thread(
        subprocess.run,
        ["node", str(PDF_CHECK), str(page), str(pdf)],
        capture_output=True, text=True, check=True, timeout=120,
    )  # fmt: skip
    report = json.loads(result.stdout)
    assert 1 <= report["pages"] <= 2, report
    assert report["overflow_px"] <= 0, report
    assert report["trail_rows"] == d.MAX_EVENTS and report["multiline_rows"] == 0, report
