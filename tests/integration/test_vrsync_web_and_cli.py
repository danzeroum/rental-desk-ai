"""Portão 6 (D118): feed VRSync ponta a ponta no painel e na linha de comando.

Rota única: XML → `.xlsx` oficial → validação oficial → rascunho → aprovação manual. Cobre
CSRF, RBAC, isolamento entre imobiliárias, limites, o link pelo fetcher (fake no ambiente de
teste) e a paridade entre o envio do `.xlsx` gerado pela CLI e a importação do feed.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from httpx2 import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.feed_fetch import FakeFeedFetcher, FeedFetchError
from app.core.config import IMPORTER_MAX_FEED_BYTES_FLOOR, Settings
from app.core.rls import global_session, tenant_session
from app.importer.__main__ import main as importer_cli
from app.importer.vrsync import convert_feed
from app.models import AppUser, AuditLog, DataSnapshot, Property, Tenant, TenantMember
from app.models.enums import MemberRole, SnapshotStatus
from tests.factories import create_tenant
from tests.integration.panel_client import PanelClient, panel_client, user_with_password

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "vrsync"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FEED_URL = "https://crm.example.com/feeds/vrsync.xml?token=segredo-do-cliente"


@dataclass
class Team:
    tenant_id: uuid.UUID
    gestor_email: str
    corretor_email: str


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _member(app: Sessions, tenant_id: uuid.UUID, role: MemberRole) -> str:
    user_id, email, hashed = user_with_password(role.value)
    async with global_session(app) as session:
        session.add(
            AppUser(id=user_id, email=email, display_name=role.value.title(), password_hash=hashed)
        )
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))
    return email


async def _team(app: Sessions, ops: Sessions, name: str) -> Team:
    tenant_id = await create_tenant(ops, name)
    gestor = await _member(app, tenant_id, MemberRole.GESTOR)
    corretor = await _member(app, tenant_id, MemberRole.CORRETOR)
    return Team(tenant_id, gestor, corretor)


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await _team(app_sessions, ops_sessions, "Imobiliária Feed")


def _feed(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _import(
    panel: PanelClient,
    content: bytes | None = None,
    *,
    name: str = "feed.xml",
    link: str = "",
    csrf: bool = True,
) -> Response:
    data = {"csrf": panel.csrf()} if csrf else {}
    if link:
        data["link_feed"] = link
    files = {"arquivo_xml": (name, content, "application/xml")} if content is not None else None
    return panel.http.post("/painel/dados/feed-xml", data=data, files=files, follow_redirects=False)


async def _snapshots(app: Sessions, tenant_id: uuid.UUID) -> list[DataSnapshot]:
    async with tenant_session(app, tenant_id) as session:
        return list((await session.execute(select(DataSnapshot))).scalars())


async def _audits(app: Sessions, tenant_id: uuid.UUID, event: str) -> list[AuditLog]:
    async with tenant_session(app, tenant_id) as session:
        query = select(AuditLog).where(AuditLog.event_type == event).order_by(AuditLog.seq)
        return list((await session.execute(query)).scalars())


async def _codes(app: Sessions, tenant_id: uuid.UUID, snapshot_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        query = select(Property.code).where(Property.snapshot_id == snapshot_id)
        return sorted((await session.execute(query)).scalars())


# --- Rascunho, conferência e aprovação ------------------------------------------------------


async def test_feed_file_becomes_a_draft_then_goes_live_only_when_approved(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel/dados")
    assert "Importar de Feed XML (VRSync / CanalPro)" in page.text
    response = _import(panel, _feed("feed_casos_de_fora.xml"), name="casos.xml")
    assert response.status_code == 303
    (snapshot,) = await _snapshots(app_sessions, team.tenant_id)
    assert snapshot.status == SnapshotStatus.DRAFT and snapshot.file_name == "casos.xml"
    async with tenant_session(app_sessions, team.tenant_id) as session:
        tenant = await session.get(Tenant, team.tenant_id)
    assert tenant is not None and tenant.active_snapshot_id is None  # sem autoaprovação

    preview = panel.get(response.headers["location"])
    assert preview.status_code == 200 and "Aprovar e pôr no ar" in preview.text
    for expected in (
        "Imóveis no feed: 14 · entram: 3 · de fora: 11 (confere)",
        "temporada ou diária (o feed não traz capacidade nem tarifas): 2 (ex.: DI05, TP06)",
        "sem preço válido para venda ou locação anual: 3 (ex.: SP02, SP03, US11)",
        "código repetido no feed (ficou a primeira ocorrência): 1 (ex.: OK01)",
        "sem link do anúncio ou das fotos: 1 (ex.: SL08)",
    ):
        assert expected in preview.text
    assert await _codes(app_sessions, team.tenant_id, snapshot.id) == ["MX04", "OK01", "SD07"]

    approved = panel.post(f"{response.headers['location']}/aprovar")
    assert approved.status_code == 303
    async with tenant_session(app_sessions, team.tenant_id) as session:
        tenant = await session.get(Tenant, team.tenant_id)
        live = await session.get(DataSnapshot, snapshot.id)
    assert tenant is not None and tenant.active_snapshot_id == snapshot.id
    assert live is not None and live.status == SnapshotStatus.APPROVED


async def test_import_is_audited_with_hashes_and_counts_only(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    content = _feed("feed_com_namespace.xml")
    assert _import(panel, content).status_code == 303
    (audit,) = await _audits(app_sessions, team.tenant_id, "vrsync_imported")
    payload = audit.payload
    assert payload["origem"] == "arquivo"
    assert (payload["lidos"], payload["validos"], payload["excluidos"]) == (3, 3, 0)
    assert len(payload["source_sha256"]) == 64 and len(payload["xlsx_sha256"]) == 64
    (snapshot,) = await _snapshots(app_sessions, team.tenant_id)
    assert payload["snapshot_id"] == str(snapshot.id)
    conversion = convert_feed(content)
    assert payload["catalog_hash"] == conversion.report.catalog_hash
    assert payload["source_sha256"] == conversion.report.source_sha256
    assert len(await _audits(app_sessions, team.tenant_id, "snapshot_imported")) == 1


async def test_feed_by_link_uses_the_fetcher_and_never_stores_the_link(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    fetcher = FakeFeedFetcher(pages={FEED_URL: _feed("feed_sem_namespace.xml")})
    panel.app.state.feed_fetcher = fetcher
    panel.login(team.gestor_email)
    response = _import(panel, link=FEED_URL)
    assert response.status_code == 303 and fetcher.calls == [FEED_URL]
    (snapshot,) = await _snapshots(app_sessions, team.tenant_id)
    assert snapshot.file_name == "feed-vrsync.xml"
    assert await _codes(app_sessions, team.tenant_id, snapshot.id) == ["SN-10", "SN-11"]
    (audit,) = await _audits(app_sessions, team.tenant_id, "vrsync_imported")
    assert audit.payload["origem"] == "link"
    assert "segredo-do-cliente" not in str(audit.payload) and "crm.example.com" not in str(
        audit.payload
    )


async def test_link_failure_shows_the_reason_and_saves_nothing(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.app.state.feed_fetcher = FakeFeedFetcher(
        pages={FEED_URL: FeedFetchError("endereço recusado: o link não aponta para a internet")}
    )
    panel.login(team.gestor_email)
    response = _import(panel, link=FEED_URL)
    assert response.status_code == 400 and "endereço recusado" in response.text
    assert "segredo-do-cliente" not in response.text
    assert await _snapshots(app_sessions, team.tenant_id) == []


# --- Recusas: nada é gravado ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "message"),
    [("feed_xxe.xml", "DTD ou entidades"), ("feed_billion_laughs.xml", "DTD ou entidades")],
)
async def test_hostile_xml_is_refused(
    panel: PanelClient, team: Team, app_sessions: Sessions, fixture: str, message: str
) -> None:
    panel.login(team.gestor_email)
    response = _import(panel, _feed(fixture))
    assert response.status_code == 400 and message in response.text
    assert await _snapshots(app_sessions, team.tenant_id) == []


async def test_empty_and_missing_input(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    assert _import(panel, b"").status_code == 400
    nothing = _import(panel)
    assert nothing.status_code == 400 and "Escolha o arquivo XML" in nothing.text
    assert await _snapshots(app_sessions, team.tenant_id) == []


def _many(count: int) -> bytes:
    listing = (
        "<Listing><ListingID>L{n:05d}</ListingID><Title>Casa {n}</Title>"
        "<TransactionType>For Sale</TransactionType>"
        "<DetailViewUrl>https://example.com/{n}</DetailViewUrl>"
        '<Details><ListPrice currency="BRL">350000</ListPrice></Details></Listing>'
    )
    body = "".join(listing.format(n=n) for n in range(count))
    return f"<ListingDataFeed><Listings>{body}</Listings></ListingDataFeed>".encode()


async def test_limits_come_from_settings_and_never_cut_silently(
    team: Team, app_sessions: Sessions, settings: Settings
) -> None:
    limited = settings.model_copy(
        update={
            "importer_max_properties": 100,
            "importer_max_feed_bytes": IMPORTER_MAX_FEED_BYTES_FLOOR,
        }
    )
    with panel_client(limited) as panel:
        panel.login(team.gestor_email)
        over = _import(panel, _many(101))
        assert over.status_code == 400 and "101 imóveis válidos e o limite é 100" in over.text
        too_big = _import(panel, b" " * (IMPORTER_MAX_FEED_BYTES_FLOOR + 1))
        assert too_big.status_code == 413
        assert await _snapshots(app_sessions, team.tenant_id) == []
        exact = _import(panel, _many(100))
        assert exact.status_code == 303
        assert "100 casas" in panel.get(exact.headers["location"]).text


# --- Acesso: CSRF, papel, login, outra imobiliária ---------------------------------------------


async def test_csrf_role_and_login_are_enforced(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    content = _feed("feed_com_namespace.xml")
    anonymous = _import(panel, content)
    assert anonymous.status_code in {303, 401, 403}
    assert anonymous.status_code != 303 or "/login" in anonymous.headers["location"]
    panel.login(team.corretor_email)
    assert _import(panel, content).status_code == 403
    panel.login(team.gestor_email)
    assert _import(panel, content, csrf=False).status_code == 403
    assert await _snapshots(app_sessions, team.tenant_id) == []


async def test_other_tenant_cannot_see_or_approve_an_imported_feed(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    rival = await _team(app_sessions, ops_sessions, "Concorrente Feed")
    with panel_client(panel.app.state.settings, flush=False) as other:
        other.app.state.auth.clock = panel.clock
        other.clock = panel.clock
        other.login(rival.gestor_email)
        response = _import(other, _feed("feed_com_namespace.xml"))
        assert response.status_code == 303
        draft_url = str(response.headers["location"])
    panel.login(team.gestor_email)
    assert panel.get(draft_url).status_code == 404
    assert panel.post(f"{draft_url}/aprovar").status_code >= 400
    assert "VD001" not in panel.get("/painel/dados").text
    assert await _snapshots(app_sessions, team.tenant_id) == []
    (draft,) = await _snapshots(app_sessions, rival.tenant_id)
    assert draft.status == SnapshotStatus.DRAFT
    async with tenant_session(app_sessions, team.tenant_id) as session:
        visible = await session.scalar(select(func.count()).select_from(DataSnapshot))
    assert visible == 0  # RLS: a versão da concorrente nem existe para esta imobiliária


# --- Linha de comando → painel (paridade entre as duas portas) -----------------------------------


async def test_cli_workbook_uploaded_matches_the_feed_import(
    panel: PanelClient, team: Team, app_sessions: Sessions, tmp_path: Path
) -> None:
    out = tmp_path / "imoveis.xlsx"
    source = FIXTURES / "feed_com_namespace.xml"
    assert importer_cli(["vrsync-convert", str(source), "--out", str(out)]) == 0
    panel.login(team.gestor_email)
    by_xlsx = panel.http.post(
        "/painel/dados", data={"csrf": panel.csrf()},
        files={"arquivo": ("imoveis.xlsx", out.read_bytes(), XLSX)}, follow_redirects=False,
    )  # fmt: skip
    by_feed = _import(panel, source.read_bytes())
    assert by_xlsx.status_code == by_feed.status_code == 303
    first, second = sorted(await _snapshots(app_sessions, team.tenant_id), key=lambda s: s.version)
    assert first.content_hash == second.content_hash
    assert await _codes(app_sessions, team.tenant_id, first.id) == ["LA002", "VD001", "VL003"]
