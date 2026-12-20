"""Central "Divulgar este imóvel" no painel (D129, DMN-05), contra o banco real.

Lista com kit por imóvel aprovado; Placa A4 (`?src=placa`) e Ficha Oficial A4 (`?src=pdf`) com QR
em SVG gerado no servidor; rascunho, retirado e outra imobiliária → 404; imobiliária suspensa →
403; corretor também usa; anônimo vai para o login; D101 em todo material (sem rua, número, CEP).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Final

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.rls import global_session, tenant_session
from app.domain import divulgacao
from app.models import AppUser, Property, Tenant, TenantMember
from app.models.enums import MemberRole, TenantStatus
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_tela_ponte import NOW, Agency, make_agency

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]

ORIGIN: Final = "https://SEU-SUBDOMINIO.example.com"
CRECI: Final = "J-00000"


@pytest.fixture
def settings() -> Settings:
    return make_settings(public_base_url=ORIGIN)


@pytest.fixture
def client(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as panel:
        panel.clock.now = NOW
        yield panel


async def _member(app: Sessions, tenant_id: uuid.UUID, role: MemberRole) -> str:
    user_id, email, hashed = user_with_password(role.value)
    async with global_session(app) as session:
        session.add(
            AppUser(id=user_id, email=email, display_name=role.value.title(), password_hash=hashed)
        )
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))
    return email


async def _set_creci(app: Sessions, tenant_id: uuid.UUID) -> None:
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id)
            .values(institutional_profile={"creci": CRECI, "service_region": "Litoral Norte"})
        )  # fmt: skip


@pytest.fixture
async def mare(ops_sessions: Sessions, app_sessions: Sessions) -> Agency:
    return await make_agency(ops_sessions, app_sessions, "Imobiliária Maré Alta")


@pytest.fixture
async def other(ops_sessions: Sessions, app_sessions: Sessions) -> Agency:
    return await make_agency(ops_sessions, app_sessions, "Imobiliária Outra Costa")


def _no_private(text: str) -> None:
    assert "Privada D101" not in text
    assert "11260" not in text
    assert "Chave na" not in text


async def test_anonymous_goes_to_login(client: PanelClient, mare: Agency) -> None:
    for url in ("/painel/imoveis", "/painel/imoveis/MA-101/placa", "/painel/imoveis/MA-101/ficha"):
        response = client.get(url)
        assert response.status_code == 303 and response.headers["location"] == "/login", url


async def test_kit_lists_only_approved_properties(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    html = client.get("/painel/imoveis").text
    assert "MA-101" in html and "MA-102" in html
    assert "MA-777" not in html and "MA-099" not in html  # rascunho e retirado: sem kit
    assert f"{ORIGIN}/i/{mare.slug}/MA-101?src=bio" in html
    assert f"{ORIGIN}/i/{mare.slug}/MA-101?src=social" in html
    assert f"{ORIGIN}/i/{mare.slug}/MA-101?src=portal" in html
    assert "informe o cód. MA-101" in html  # chamada de portal no Modo Número, sem link
    assert "Divulgar imóveis" in html  # item do menu
    _no_private(html)


async def test_kit_search_filters(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    html = client.get("/painel/imoveis?q=vista").text
    assert "MA-102" in html and "/painel/imoveis/MA-101/placa" not in html


async def test_broker_prints_placa_with_local_qr(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    await _set_creci(app_sessions, mare.tenant_id)
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.CORRETOR))
    response = client.get("/painel/imoveis/ma-101/placa")
    assert response.status_code == 200
    html = response.text
    assert f"Imobiliária Maré Alta · CRECI {CRECI}" in html
    assert divulgacao.PLACA_HEADER in html and "TEMPORADA" in html and "REF. MA-101" in html
    assert "Praia da Enseada" in html and divulgacao.PLACA_FOOTER in html
    assert "<svg" in html and "<img" not in html  # QR inline, sem foto, sem API externa
    assert "http" not in html.split("<svg", 1)[1].split("</svg>", 1)[0].replace(
        "http://www.w3.org/2000/svg", ""
    )
    assert response.headers["content-security-policy"].startswith("default-src 'self'")
    _no_private(html)


async def test_placa_without_creci_omits_it(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    html = client.get("/painel/imoveis/MA-101/placa").text
    assert "CRECI" not in html


async def test_ficha_has_table_notice_and_pdf_qr(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    await _set_creci(app_sessions, mare.tenant_id)
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    response = client.get("/painel/imoveis/MA-101/ficha")
    assert response.status_code == 200
    html = response.text
    assert divulgacao.FICHA_NOTICE in html and divulgacao.FICHA_FOOTER in html
    assert "23/11/2026" in html and f"CRECI {CRECI}" in html
    assert "Código" in html and "Tipologia" in html and "4 dorms." in html
    assert "<svg" in html
    assert "img-src 'self' data: blob:;" in response.headers["content-security-policy"]
    _no_private(html)


async def test_ficha_with_direct_photo_allows_only_https_images(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    async with tenant_session(app_sessions, mare.tenant_id) as session:
        await session.execute(
            update(Property).where(Property.code == "MA-102")
            .values(photos_url="https://imob.example.com/fotos/ma-102.jpg")
        )  # fmt: skip
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    response = client.get("/painel/imoveis/MA-102/ficha")
    assert 'src="https://imob.example.com/fotos/ma-102.jpg"' in response.text
    csp = response.headers["content-security-policy"]
    assert "img-src 'self' data: https:" in csp and "script-src 'self'" in csp


@pytest.mark.parametrize("kind", ["placa", "ficha"])
async def test_draft_withdrawn_and_unknown_are_404(
    client: PanelClient, mare: Agency, app_sessions: Sessions, kind: str
) -> None:
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    for ref in ("MA-777", "MA-099", "MA-999", "..%2Fx"):
        assert client.get(f"/painel/imoveis/{ref}/{kind}").status_code == 404, ref


@pytest.mark.parametrize("kind", ["placa", "ficha"])
async def test_other_agency_property_is_invisible(
    client: PanelClient, mare: Agency, other: Agency, app_sessions: Sessions, kind: str
) -> None:
    async with tenant_session(app_sessions, other.tenant_id) as session:
        await session.execute(
            update(Property).where(Property.code == "MA-102").values(code="OC-500")
        )
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    response = client.get(f"/painel/imoveis/OC-500/{kind}")
    assert response.status_code == 404
    assert other.slug not in response.text and "Outra Costa" not in response.text
    own = client.get(f"/painel/imoveis/MA-101/{kind}").text
    assert other.slug not in own and "Outra Costa" not in own
    assert other.slug not in client.get("/painel/imoveis").text


async def test_suspended_agency_gets_no_new_material(
    client: PanelClient, mare: Agency, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    client.login(await _member(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == mare.tenant_id)
            .values(status=TenantStatus.SUSPENDED, suspended_at=NOW)
        )  # fmt: skip
    for kind in ("placa", "ficha"):
        response = client.get(f"/painel/imoveis/MA-101/{kind}")
        assert response.status_code == 403, kind
        assert "<svg" not in response.text
    listing = client.get("/painel/imoveis")
    assert listing.status_code == 200
    assert "MA-101" not in listing.text and "suspensa ou arquivada" in listing.text
