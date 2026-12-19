"""verify-audit-chain (D121): recálculo fora do banco igual a `audit_log_verify`, na CLI."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.cli import main
from app.core.audit import append_audit, first_broken_seq
from app.core.db import async_url
from app.core.rls import scoped_session_factory, tenant_session
from app.models import TenantMember
from app.models.enums import MemberRole
from app.workers import audit_integrity
from tests.conftest import (
    TEST_DATABASE_MIGRATION_URL,
    TEST_DATABASE_OPS_URL,
    TEST_DATABASE_URL,
    make_settings,
)
from tests.factories import create_tenant, create_user

pytestmark = pytest.mark.integration

ODD_PAYLOADS: list[dict[str, Any]] = [
    {"b": [1, {"ç": "ã", "z": None}], "a": True, "n": 1.50},
    {"texto": 'linha\ncom "aspas" e \\ barra', "vazio": {}},
    {"i": 3},
]


def _sessions(url: str) -> async_sessionmaker[AsyncSession]:
    return scoped_session_factory(create_async_engine(async_url(url), poolclass=NullPool))


async def _seed(tenant_name: str) -> tuple[uuid.UUID, uuid.UUID]:
    app, ops = _sessions(TEST_DATABASE_URL), _sessions(TEST_DATABASE_OPS_URL)
    tenant = await create_tenant(ops, tenant_name)
    gestor = await create_user(app)
    async with tenant_session(app, tenant) as session:
        session.add(TenantMember(tenant_id=tenant, user_id=gestor, role=MemberRole.CORRETOR))
    for payload in ODD_PAYLOADS:
        async with tenant_session(app, tenant) as session:
            await append_audit(
                session, tenant_id=tenant, event_type="teste",
                payload={**payload, "user_id": str(gestor)}, conversation_id=None,
                snapshot_hash="cd" * 32,
            )  # fmt: skip
    return tenant, gestor


async def _tamper(tenant: uuid.UUID, seq: int) -> None:
    engine = create_async_engine(async_url(TEST_DATABASE_MIGRATION_URL), poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(  # FORCE RLS vale até para o dono do esquema
            text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(tenant)}
        )
        await conn.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_immutable"))
        await conn.execute(
            text("UPDATE audit_log SET event_type = 'forjado' WHERE tenant_id = :t AND seq = :s"),
            {"t": str(tenant), "s": seq},
        )
        await conn.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_immutable"))
    await engine.dispose()


async def _both(tenant: uuid.UUID) -> tuple[Any, int | None]:
    app = _sessions(TEST_DATABASE_URL)
    async with tenant_session(app, tenant) as session:
        report = await audit_integrity.verify(session, [tenant], batch_size=2)
        return report, await first_broken_seq(session, tenant)


@pytest.fixture(autouse=True)
def cli_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = make_settings(database_ops_url=TEST_DATABASE_OPS_URL)
    monkeypatch.setattr("app.cli.get_settings", lambda: settings)


def test_intact_chain_matches_the_database_function() -> None:
    tenant, _ = asyncio.run(_seed("Corrente Íntegra"))
    report, db_broken = asyncio.run(_both(tenant))
    assert db_broken is None
    assert report.as_dict() == {
        "ok": True, "total_checked": 3, "tenants_checked": 1, "broken_links": [],
    }  # fmt: skip


def test_tampering_found_at_the_same_seq_as_the_database(
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant, gestor = asyncio.run(_seed("Corrente Adulterada"))
    asyncio.run(_tamper(tenant, 2))
    report, db_broken = asyncio.run(_both(tenant))
    assert db_broken == 2
    assert [b.as_dict() for b in report.broken_links] == [
        {"tenant_id": str(tenant), "seq": 2, "reason": "hash_divergente", "actor": "gestor"}
    ]
    assert main(["verify-audit-chain", "--tenant-id", str(tenant), "--json"]) == 1
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["ok"] is False and data["broken_links"][0]["seq"] == 2
    for leaked in (str(gestor), "@exemplo.com", "Pessoa de Teste", "forjado", "linha"):
        assert leaked not in out


def test_cli_exit_zero_and_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    tenant, _ = asyncio.run(_seed("Corrente na CLI"))
    assert main(["verify-audit-chain", "--tenant-id", str(tenant)]) == 0
    assert "Corrente íntegra: 3 evento(s) em 1 imobiliária(s)" in capsys.readouterr().out


def test_all_tenants_with_the_ops_role(capsys: pytest.CaptureFixture[str]) -> None:
    tenant, _ = asyncio.run(_seed("Corrente Global"))
    asyncio.run(_tamper(tenant, 3))
    code = main(["verify-audit-chain", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 1 and data["tenants_checked"] >= 1
    assert {"tenant_id": str(tenant), "seq": 3, "reason": "hash_divergente",
            "actor": "gestor"} in data["broken_links"]  # fmt: skip


def test_all_tenants_without_ops_url_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("app.cli.get_settings", make_settings)
    assert main(["verify-audit-chain"]) == 1
    assert "DATABASE_OPS_URL" in capsys.readouterr().err
