"""Tela-Ponte `/i/{slug}/{ref}` e redirect fechado `/go/{destino}` (D129), contra o banco real.

Ativo com Open Graph e reserva de `og:image`; retirado → fallback gentil com semelhantes;
rascunho, inexistente e imobiliária suspensa/arquivada → o mesmo 404; isolamento entre
imobiliárias; `?src=` em lista fechada; prévia social separada do visitante humano; destino só do
cadastro (sem redirect aberto); 429 com `Retry-After`; zero `Set-Cookie`; Botão 2 condicional;
D101 (sem rua, número nem CEP em lugar nenhum da resposta).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Final

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import DataSnapshot, Property, Rate, ShareCounter, Tenant, TenantRoute
from app.models.enums import SnapshotSource, SnapshotStatus, TenantStatus
from app.models.tenant import WhatsAppAccount
from app.onboarding import SLUG_CHANNEL
from tests.conftest import make_settings
from tests.factories import create_tenant
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]

NOW: Final = datetime(2026, 11, 23, 13, 0, tzinfo=UTC)
HUMAN: Final = {
    "user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) AppleWebKit/605.1.15 Mobile/15E148"
}
WHATSAPP_PREVIEW: Final = {"user-agent": "WhatsApp/2.24.1.6 A"}
CURL: Final = {"user-agent": "curl/8.5.0"}
PHONE: Final = "+55 00 00000-0000"
ADDRESS: Final = "Rua Privada D101, 999"
CEP: Final = "11260-999"
SEAL: Final = "Valor conferido na ficha aprovada · Atendimento 24h"


@dataclass(frozen=True)
class Agency:
    tenant_id: uuid.UUID
    slug: str


async def _snapshot(
    session: AsyncSession, tenant_id: uuid.UUID, version: int, status: SnapshotStatus
) -> DataSnapshot:
    approved = status in {SnapshotStatus.APPROVED, SnapshotStatus.SUPERSEDED}
    snap = DataSnapshot(
        tenant_id=tenant_id, version=version, source=SnapshotSource.UPLOAD, status=status,
        content_hash=hashlib.sha256(f"{tenant_id}{version}".encode()).hexdigest(),
        approved_at=NOW if approved else None,
    )  # fmt: skip
    session.add(snap)
    await session.flush()
    return snap


def _property(tenant_id: uuid.UUID, snapshot_id: uuid.UUID, code: str, **extra: object) -> Property:
    values: dict[str, object] = {
        "title": "Casa Maré Alta", "neighborhood": "Praia da Enseada", "max_guests": 8,
        "bedrooms": 4, "suites": 2, "parking_spots": 2, "has_pool": True, "property_type": "casa",
        "address": ADDRESS, "postal_code": CEP, "public_notes": f"Chave na {ADDRESS}",
    }  # fmt: skip
    values.update(extra)
    return Property(tenant_id=tenant_id, snapshot_id=snapshot_id, code=code, **values)


async def make_agency(ops: Sessions, app: Sessions, name: str, whatsapp: bool = True) -> Agency:
    tenant_id = await create_tenant(ops, name)
    async with tenant_session(app, tenant_id) as s:
        tenant = await s.scalar(select(Tenant).where(Tenant.id == tenant_id))
        assert tenant is not None
        slug = tenant.slug
        s.add(TenantRoute(channel=SLUG_CHANNEL, external_id=slug, tenant_id=tenant_id))
        if whatsapp:
            s.add(WhatsAppAccount(tenant_id=tenant_id, phone_number_id=uuid.uuid4().hex,
                                  display_phone=PHONE))  # fmt: skip
        old = await _snapshot(s, tenant_id, 1, SnapshotStatus.SUPERSEDED)
        s.add_all([
            _property(tenant_id, old.id, "MA-099", title="Casa antiga"),
            _property(tenant_id, old.id, "MA-101"),
        ])  # fmt: skip
        live = await _snapshot(s, tenant_id, 2, SnapshotStatus.APPROVED)
        s.add_all([
            _property(tenant_id, live.id, "MA-101", photos_url="https://imob.example.com/ma-101"),
            _property(tenant_id, live.id, "MA-102", title="Casa Vista Mar"),
            Rate(tenant_id=tenant_id, snapshot_id=live.id, property_code="MA-101",
                 start_date=date(2027, 1, 2), end_date=date(2027, 2, 5), daily_cents=203_000),
            Rate(tenant_id=tenant_id, snapshot_id=live.id, property_code="MA-101",
                 start_date=date(2026, 1, 2), end_date=date(2026, 2, 5), daily_cents=9_900),
        ])  # fmt: skip
        draft = await _snapshot(s, tenant_id, 3, SnapshotStatus.DRAFT)
        s.add(_property(tenant_id, draft.id, "MA-777", title="Rascunho"))
        await s.flush()
        await s.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(active_snapshot_id=live.id)
        )
    return Agency(tenant_id, slug)


async def counters(app: Sessions, tenant_id: uuid.UUID) -> dict[tuple[str, str, str, str], int]:
    async with tenant_session(app, tenant_id) as s:
        rows = (await s.execute(select(ShareCounter))).scalars()
        return {(r.property_ref, r.source, r.visitor_bucket, r.event_type): r.count for r in rows}


@pytest.fixture
def settings() -> Settings:
    return make_settings(public_base_url="https://SEU-SUBDOMINIO.example.com")


@pytest.fixture
def client(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as panel:
        panel.clock.now = NOW
        yield panel


@pytest.fixture
async def agency(ops_sessions: Sessions, app_sessions: Sessions) -> Agency:
    return await make_agency(ops_sessions, app_sessions, "Imobiliária Maré Alta")


def _no_private(text: str) -> None:
    assert "Privada D101" not in text
    assert "11260" not in text
    assert "Chave na" not in text


def _meta(html: str, prop: str) -> str:
    found = re.search(rf'<meta (?:property|name)="{re.escape(prop)}" content="([^"]*)"', html)
    assert found, prop
    return found.group(1)


# --- Caso A: ativo ----------------------------------------------------------------------------


def test_active_listing_renders_bridge_with_open_graph(client: PanelClient, agency: Agency) -> None:
    response = client.get(f"/i/{agency.slug}/MA-101?src=placa", headers=HUMAN)
    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert "set-cookie" not in response.headers
    html = response.text
    assert _meta(html, "og:title") == "Casa · Praia da Enseada — Cód. MA-101"
    assert _meta(html, "og:description") == ("Temporada: diárias a partir de R$ 2.030,00 · " + SEAL)
    assert _meta(html, "og:image").startswith(
        "https://SEU-SUBDOMINIO.example.com/static/divulgacao/og-imovel.png?v="
    )
    assert _meta(html, "og:url") == f"https://SEU-SUBDOMINIO.example.com/i/{agency.slug}/MA-101"
    assert _meta(html, "og:type") == "website"
    assert _meta(html, "twitter:card") == "summary_large_image"
    assert "REF. MA-101" in html and "Valor conferido na ficha aprovada · Atendimento 24h" in html
    assert f'href="/i/{agency.slug}/MA-101/go/whatsapp?src=placa"' in html
    assert f'href="/i/{agency.slug}/MA-101/go/site?src=placa"' in html
    assert "<script" not in html and "<form" not in html
    assert "Atendimento automático · Imobiliária Maré Alta · Atendimento 24h" in html
    _no_private(html)


def test_csp_blocks_scripts_and_allows_only_https_images(
    client: PanelClient, agency: Agency
) -> None:
    csp = client.get(f"/i/{agency.slug}/MA-101", headers=HUMAN).headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp
    assert "img-src 'self' https:" in csp and "form-action 'none'" in csp


def test_ref_is_case_insensitive(client: PanelClient, agency: Agency) -> None:
    assert client.get(f"/i/{agency.slug}/ma-101", headers=HUMAN).status_code == 200


def test_site_button_only_with_valid_link(client: PanelClient, agency: Agency) -> None:
    html = client.get(f"/i/{agency.slug}/MA-102", headers=HUMAN).text
    assert "/go/whatsapp" in html
    assert "/go/site" not in html and "Ver mais detalhes no site" not in html
    assert client.get(f"/i/{agency.slug}/MA-102/go/site").status_code == 404


async def test_photo_link_with_image_becomes_og_image(
    client: PanelClient, agency: Agency, app_sessions: Sessions
) -> None:
    async with tenant_session(app_sessions, agency.tenant_id) as s:
        await s.execute(
            update(Property).where(Property.code == "MA-102")
            .values(photos_url="https://imob.example.com/fotos/ma-102.jpg")
        )  # fmt: skip
    html = client.get(f"/i/{agency.slug}/MA-102", headers=HUMAN).text
    assert _meta(html, "og:image") == "https://imob.example.com/fotos/ma-102.jpg"
    assert '<img src="https://imob.example.com/fotos/ma-102.jpg"' in html


def test_without_whatsapp_number_there_is_no_whatsapp_button(
    client: PanelClient, ops_sessions: Sessions, app_sessions: Sessions
) -> None:
    other = client.run(make_agency, ops_sessions, app_sessions, "Sem número", False)
    html = client.get(f"/i/{other.slug}/MA-101", headers=HUMAN).text
    assert "/go/whatsapp" not in html
    assert client.get(f"/i/{other.slug}/MA-101/go/whatsapp").status_code == 404


# --- Caso B: retirado -------------------------------------------------------------------------


def test_withdrawn_listing_shows_gentle_fallback(client: PanelClient, agency: Agency) -> None:
    response = client.get(f"/i/{agency.slug}/MA-099?src=placa", headers=HUMAN)
    assert response.status_code == 200
    html = response.text
    assert "Este imóvel não consta mais neste plantão — veja opções semelhantes" in html
    assert f'href="/i/{agency.slug}/MA-101?src=placa"' in html  # mesmo bairro
    assert f'href="/i/{agency.slug}/MA-099/go/whatsapp?src=placa"' in html
    assert "/go/site" not in html
    assert "Casa antiga" not in html  # do imóvel retirado só o código
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    _no_private(html)


def test_withdrawn_whatsapp_still_works(client: PanelClient, agency: Agency) -> None:
    response = client.get(f"/i/{agency.slug}/MA-099/go/whatsapp?src=placa", headers=HUMAN)
    assert response.status_code == 302
    assert response.headers["location"].startswith("https://wa.me/5500000000000?text=")


# --- Caso C: 404 limpo ------------------------------------------------------------------------


@pytest.mark.parametrize("ref", ["MA-777", "NAO-EXISTE", "MA%20101", "-X", "A" * 25])
def test_draft_unknown_or_malformed_ref_is_404(
    client: PanelClient, agency: Agency, ref: str
) -> None:
    response = client.get(f"/i/{agency.slug}/{ref}", headers=HUMAN)
    assert response.status_code == 404
    assert response.text == "Página não encontrada."
    assert "set-cookie" not in response.headers


def test_unknown_slug_is_the_same_404(client: PanelClient, agency: Agency) -> None:
    known_missing = client.get(f"/i/{agency.slug}/NAO-EXISTE", headers=HUMAN)
    unknown_slug = client.get("/i/slug-que-nao-existe/MA-101", headers=HUMAN)
    assert unknown_slug.status_code == known_missing.status_code == 404
    assert unknown_slug.text == known_missing.text


@pytest.mark.parametrize("status", [TenantStatus.SUSPENDED, TenantStatus.ARCHIVED])
def test_tenant_out_of_service_is_404(
    client: PanelClient, agency: Agency, ops_sessions: Sessions, status: TenantStatus
) -> None:
    async def suspend() -> None:
        async with ops_sessions() as s, s.begin():
            values: dict[str, object] = {"status": status, "suspended_at": NOW}
            if status is TenantStatus.ARCHIVED:
                values["archived_at"] = NOW
            await s.execute(update(Tenant).where(Tenant.id == agency.tenant_id).values(**values))

    client.run(suspend)
    for path in ("MA-101", "MA-099", "MA-101/go/whatsapp", "MA-101/go/site"):
        assert client.get(f"/i/{agency.slug}/{path}", headers=HUMAN).status_code == 404


# --- Isolamento entre imobiliárias ------------------------------------------------------------


def test_cross_tenant_isolation(
    client: PanelClient, agency: Agency, ops_sessions: Sessions, app_sessions: Sessions
) -> None:
    other = client.run(make_agency, ops_sessions, app_sessions, "Outra Imobiliária")

    async def only_other_has(code: str) -> None:
        async with tenant_session(app_sessions, other.tenant_id) as s:
            snap: uuid.UUID | None = await s.scalar(
                select(Tenant.active_snapshot_id).where(Tenant.id == other.tenant_id)
            )
            assert snap is not None
            s.add(_property(other.tenant_id, snap, code, title="Exclusivo da outra"))

    client.run(only_other_has, "OUT-555")
    assert client.get(f"/i/{other.slug}/OUT-555", headers=HUMAN).status_code == 200
    assert client.get(f"/i/{agency.slug}/OUT-555", headers=HUMAN).status_code == 404
    assert client.get(f"/i/{agency.slug}/OUT-555/go/whatsapp", headers=HUMAN).status_code == 404
    page = client.get(f"/i/{other.slug}/MA-101", headers=HUMAN).text
    assert "Outra Imobiliária" in page and "Imobiliária Maré Alta" not in page
    seen = client.run(counters, app_sessions, agency.tenant_id)
    assert all(ref != "OUT-555" for ref, *_ in seen)


# --- Telemetria anônima -----------------------------------------------------------------------


def test_counts_humans_previews_and_clicks_separately(
    client: PanelClient, agency: Agency, app_sessions: Sessions
) -> None:
    client.get(f"/i/{agency.slug}/MA-101?src=placa", headers=HUMAN)
    client.get(f"/i/{agency.slug}/MA-101?src=placa", headers=HUMAN)
    client.get(f"/i/{agency.slug}/MA-101?src=social", headers=WHATSAPP_PREVIEW)
    client.get(f"/i/{agency.slug}/MA-101?src=olx", headers=HUMAN)
    client.get(f"/i/{agency.slug}/MA-101", headers=CURL)
    client.get(f"/i/{agency.slug}/MA-099?src=pdf", headers=HUMAN)
    client.get(f"/i/{agency.slug}/MA-101/go/whatsapp?src=placa", headers=HUMAN)
    client.get(f"/i/{agency.slug}/MA-101/go/site?src=bio", headers=HUMAN)
    seen = client.run(counters, app_sessions, agency.tenant_id)
    assert seen == {
        ("MA-101", "placa", "visitante_humano", "view"): 2,
        ("MA-101", "social", "preview_social", "preview_social"): 1,
        ("MA-101", "direto", "visitante_humano", "view"): 1,
        ("MA-099", "pdf", "visitante_humano", "fallback_view"): 1,
        ("MA-101", "placa", "visitante_humano", "click_whatsapp"): 1,
        ("MA-101", "bio", "visitante_humano", "click_site"): 1,
    }


async def test_counter_table_has_no_personal_columns(app_sessions: Sessions) -> None:
    columns = set(ShareCounter.__table__.columns.keys())
    assert columns == {
        "id",
        "tenant_id",
        "day",
        "property_ref",
        "source",
        "visitor_bucket",
        "event_type",
        "count",
    }


# --- Redirect fechado -------------------------------------------------------------------------


def test_go_whatsapp_and_site_targets_come_from_catalog(
    client: PanelClient, agency: Agency
) -> None:
    whatsapp = client.get(
        f"/i/{agency.slug}/MA-101/go/whatsapp?src=placa&url=https://evil.example.com", headers=HUMAN
    )
    assert whatsapp.status_code == 302
    assert whatsapp.headers["location"] == (
        "https://wa.me/5500000000000?text=Ol%C3%A1%21%20Vi%20o%20im%C3%B3vel%20c%C3%B3d.%20MA-101%20e%20quero%20saber%20mais."
    )
    site = client.get(
        f"/i/{agency.slug}/MA-101/go/site?next=//evil.example.com&to=https://evil.example.com",
        headers=HUMAN,
    )
    assert site.status_code == 302
    assert site.headers["location"] == "https://imob.example.com/ma-101"
    assert "set-cookie" not in site.headers


@pytest.mark.parametrize(
    "destino",
    ["url", "https:%2F%2Fevil.example.com", "WHATSAPP", "site.example.com", "javascript:x"],
)
def test_go_rejects_any_other_destination(
    client: PanelClient, agency: Agency, destino: str
) -> None:
    response = client.get(f"/i/{agency.slug}/MA-101/go/{destino}", headers=HUMAN)
    assert response.status_code == 404
    assert "location" not in response.headers


async def test_unsafe_catalog_link_never_becomes_redirect(
    client: PanelClient, agency: Agency, app_sessions: Sessions
) -> None:
    async with tenant_session(app_sessions, agency.tenant_id) as s:
        await s.execute(
            update(Property)
            .where(Property.code == "MA-102")
            .values(photos_url="javascript:alert(1)")
        )
    assert client.get(f"/i/{agency.slug}/MA-102/go/site").status_code == 404
    assert "javascript:" not in client.get(f"/i/{agency.slug}/MA-102", headers=HUMAN).text


# --- Limite de ritmo --------------------------------------------------------------------------


def test_rate_limit_returns_429_with_retry_after(agency: Agency) -> None:
    with panel_client(make_settings(share_rate_per_minute=3)) as panel:
        codes = [panel.get(f"/i/{agency.slug}/MA-101", headers=HUMAN).status_code for _ in range(3)]
        assert codes == [200, 200, 200]
        limited = panel.get("/i/qualquer-slug/QUALQUER", headers=HUMAN)
        assert limited.status_code == 429
        assert 1 <= int(limited.headers["retry-after"]) <= 60
        assert "set-cookie" not in limited.headers
        assert panel.get(f"/i/{agency.slug}/MA-101/go/whatsapp").status_code == 429


# --- Slug imutável ----------------------------------------------------------------------------


async def test_slug_is_immutable_in_database(agency: Agency, ops_sessions: Sessions) -> None:
    from sqlalchemy.exc import DBAPIError  # noqa: PLC0415

    with pytest.raises(DBAPIError, match="imutável"):
        async with ops_sessions() as s, s.begin():
            await s.execute(
                update(Tenant).where(Tenant.id == agency.tenant_id).values(slug="outro-slug")
            )
