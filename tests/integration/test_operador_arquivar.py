"""Arquivar e desarquivar imobiliária e o filtro da tela Saúde (D097): o padrão mostra só as
ativas, "Suspensas e arquivadas" mostra o resto e as contagens aparecem em todas as abas."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.rls import tenant_session
from app.domain import tenant_admin as rules
from app.domain.tenant_admin import AdminError
from app.models import AuditLog, CalendarFeed, Tenant
from app.models.enums import TenantStatus
from app.scheduler.runner import active_tenants, tenants_with
from app.web.routes_operator import (
    EMPTY_FILTER,
    FILTERS,
    apply_filter,
    filter_counts,
    normalize_filter,
)
from tests.factories import create_tenant
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_operador_imobiliarias import _gestor, _operator, _tenant
from tests.integration.test_panel_operator import Sessions, _user
from tests.integration.test_pipeline import keyring  # noqa: F401 - fixture

pytestmark = pytest.mark.integration


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def _counts(page: str) -> dict[str, int]:
    found = re.findall(r"(Ativas|Suspensas e arquivadas|Todas) \((\d+)\)", page)
    return {label: int(number) for label, number in found}


async def _trio(ops: Sessions) -> tuple[str, str, str, tuple[uuid.UUID, ...]]:
    tag = uuid.uuid4().hex[:6]
    names = (f"Ativa {tag}", f"Suspensa {tag}", f"Arquivada {tag}")
    ids = (
        await create_tenant(ops, names[0]),
        await create_tenant(ops, names[1], status=TenantStatus.SUSPENDED),
        await create_tenant(ops, names[2], status=TenantStatus.ARCHIVED),
    )
    return names[0], names[1], names[2], ids


async def test_health_defaults_to_active_and_switches_filter(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    active, suspended, archived, _ = await _trio(ops_sessions)
    await _operator(panel, app_sessions)

    default = panel.get("/operador").text
    assert active in default and suspended not in default and archived not in default
    assert 'aria-current="page">Ativas (' in default
    counts = _counts(default)
    assert counts["Ativas"] + counts["Suspensas e arquivadas"] == counts["Todas"]
    assert counts["Suspensas e arquivadas"] >= 2

    same_as_default = panel.get("/operador?filtro=ativas").text
    assert active in same_as_default and suspended not in same_as_default
    garbage = panel.get("/operador?filtro=qualquer-coisa").text
    assert active in garbage and archived not in garbage  # valor desconhecido = padrão

    off = panel.get("/operador?filtro=suspensas").text
    assert active not in off and suspended in off and archived in off
    assert 'aria-current="page">Suspensas e arquivadas (' in off
    assert "Suspensa</span>" in off and "Arquivada</span>" in off  # selos distintos
    assert _counts(off) == counts  # as contagens não mudam com o filtro

    everything = panel.get("/operador?filtro=todas").text
    assert all(name in everything for name in (active, suspended, archived))


def test_filter_helpers_and_empty_state_texts() -> None:
    assert set(EMPTY_FILTER) == set(FILTERS)
    assert normalize_filter("") == normalize_filter("x") == "ativas"
    assert normalize_filter("suspensas") == "suspensas" and normalize_filter("todas") == "todas"
    empty = {"ativas": 0, "suspensas": 0, "todas": 0}
    assert filter_counts([]) == empty and apply_filter([], "suspensas") == []


async def test_archive_and_unarchive_keep_history_and_follow_the_rules(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await create_tenant(ops_sessions, f"Imobiliária Arquivo {uuid.uuid4().hex[:6]}")
    gestor_email = await _gestor(app_sessions, tenant_id)
    await _operator(panel, app_sessions)
    base = f"/operador/imobiliarias/{tenant_id}"

    too_early = panel.post(f"{base}/arquivar", {"motivo": "contrato encerrado"})
    assert too_early.status_code == 400 and "suspenda" in too_early.text
    panel.post(f"{base}/suspender", {"motivo": "contrato encerrado"})
    no_reason = panel.post(f"{base}/arquivar", {"motivo": " "})
    assert no_reason.status_code == 400 and "motivo" in no_reason.text

    done = panel.post(f"{base}/arquivar", {"motivo": "contrato encerrado, (11) 98888-7777"})
    assert done.status_code == 303 and done.headers["location"].endswith("ok=arquivada")
    tenant = await _tenant(app_sessions, tenant_id)
    assert tenant.status == "archived" and tenant.archived_at is not None
    assert tenant.status_before_suspension == "active"  # a reativação continua possível
    again = panel.post(f"{base}/arquivar", {"motivo": "de novo por engano"})
    assert again.status_code == 400 and "já está arquivada" in again.text
    react = panel.post(f"{base}/reativar", {"motivo": "tentativa direta"})
    assert react.status_code == 400 and "desarquive" in react.text
    suspend = panel.post(f"{base}/suspender", {"motivo": "tentativa direta"})
    assert suspend.status_code == 400
    assert "desarquive" in panel.get(base).text.lower() or "Desarquivar" in panel.get(base).text

    hidden = panel.get("/operador").text
    assert tenant.name not in hidden and tenant.name in panel.get("/operador?filtro=suspensas").text

    panel.post("/sair", {})
    panel.login(gestor_email)
    assert "arquivada" in panel.get("/painel").text
    blocked = panel.post("/painel/pausa", {"action": "pausar"})
    assert blocked.status_code == 403 and "arquivada" in blocked.text
    panel.post("/sair", {})
    await _operator(panel, app_sessions)

    back = panel.post(f"{base}/desarquivar", {"motivo": "cliente voltou"})
    assert back.status_code == 303 and back.headers["location"].endswith("ok=desarquivada")
    tenant = await _tenant(app_sessions, tenant_id)
    assert tenant.status == "suspended" and tenant.archived_at is None
    twice = panel.post(f"{base}/desarquivar", {"motivo": "de novo"})
    assert twice.status_code == 400 and "não está arquivada" in twice.text
    assert panel.post(f"{base}/reativar", {"motivo": "pagamento ok"}).status_code == 303
    assert (await _tenant(app_sessions, tenant_id)).status == "active"

    async with tenant_session(app_sessions, tenant_id) as session:
        events = [
            e.event_type for e in await session.scalars(select(AuditLog).order_by(AuditLog.seq))
        ]
        archived_event = await session.scalar(
            select(AuditLog).where(AuditLog.event_type == "tenant_archived")
        )
    assert events[-4:] == ["tenant_suspended", "tenant_archived", "tenant_unarchived",
                           "tenant_reactivated"]  # fmt: skip
    assert archived_event is not None and "98888" not in archived_event.payload["reason"]


async def test_database_only_lets_operators_archive(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    regular, _ = await _user(app_sessions, operator=False)
    operator, _ = await _user(app_sessions, operator=True)
    tenant_id = await create_tenant(ops_sessions, "Imobiliária Guarda", TenantStatus.SUSPENDED)
    with pytest.raises(DBAPIError, match="só o operador"):
        async with tenant_session(app_sessions, tenant_id, user_id=regular) as session:
            await session.execute(update(Tenant).values(status=TenantStatus.ARCHIVED))
    async with tenant_session(app_sessions, tenant_id, user_id=operator) as session:
        await session.execute(update(Tenant).values(status=TenantStatus.ARCHIVED))
    with pytest.raises(DBAPIError, match="só o operador"):
        async with tenant_session(app_sessions, tenant_id, user_id=regular) as session:
            await session.execute(update(Tenant).values(status=TenantStatus.ACTIVE))


async def test_archived_tenant_is_out_of_every_periodic_job(
    app_sessions: Sessions, ops_sessions: Sessions, ops_engine: AsyncEngine
) -> None:
    live = await create_tenant(ops_sessions, "Imobiliária No Ar")
    archived = await create_tenant(ops_sessions, "Imobiliária Arquivada", TenantStatus.ARCHIVED)
    for tenant_id in (live, archived):
        async with tenant_session(app_sessions, tenant_id) as session:
            session.add(CalendarFeed(
                tenant_id=tenant_id, property_code="CASA-07", label="Airbnb",
                url_enc=b"x", url_hint="airbnb.com/…123"))  # fmt: skip
    synced = await tenants_with(ops_engine, "calendar_feed")
    assert live in synced and archived not in synced
    assert archived not in await active_tenants(ops_engine)


def test_archive_rules_are_pure() -> None:
    for status in ("active", "shadow", "onboarding", "archived"):
        with pytest.raises(AdminError):
            rules.can_archive(status)
    rules.can_archive("suspended")
    rules.can_unarchive("archived")
    with pytest.raises(AdminError):
        rules.can_unarchive("suspended")
    with pytest.raises(AdminError):
        rules.can_suspend("archived")
