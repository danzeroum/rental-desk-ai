"""Script de auditoria de isolamento (scripts/check_isolation.sh): roda com o papel da aplicação,
abre o contexto de cada imobiliária e falha se algo de outra aparecer."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.conftest import TEST_DATABASE_OPS_URL, TEST_DATABASE_URL
from tests.factories import create_tenant, create_user, seed_tenant_data, tenant_slug

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("psql") is None, reason="psql não instalado"),
]
BASH = shutil.which("bash") or "/bin/bash"
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_isolation.sh"


def run(app_url: str, adm_url: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {"CHECK_DATABASE_URL": app_url, "PATH": "/usr/bin:/bin"}
    if adm_url is not None:
        env["CHECK_DATABASE_ADM_URL"] = adm_url
    return subprocess.run(  # noqa: S603 - script do próprio repositório
        [BASH, str(SCRIPT)], env=env,
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip


async def test_each_tenant_sees_only_its_rows(
    app_sessions: async_sessionmaker[AsyncSession], ops_sessions: async_sessionmaker[AsyncSession]
) -> None:
    slugs = []
    for name in ("Imobiliária Rita Teste", "Imobiliária Rodrigues Teste"):
        tenant = await create_tenant(ops_sessions, name)
        await seed_tenant_data(app_sessions, tenant, await create_user(app_sessions))
        slugs.append(tenant_slug(tenant))
    result = run(TEST_DATABASE_URL, TEST_DATABASE_OPS_URL)
    assert result.returncode == 0, result.stderr
    assert "OK sem contexto" in result.stderr
    for slug in slugs:
        line = next(x for x in result.stderr.splitlines() if f"OK {slug}" in x)
        assert "imóveis aprovados" in line and "canais [telegram (desativado)]" in line
    assert "ISOLAMENTO OK" in result.stderr and "FALHA" not in result.stderr


def test_role_that_bypasses_rls_is_refused() -> None:
    result = run(TEST_DATABASE_OPS_URL, TEST_DATABASE_OPS_URL)
    assert result.returncode != 0
    assert "ignora RLS" in result.stderr
