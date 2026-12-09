# ruff: noqa: F811 - a fixture `keyring` vem de test_pipeline
"""Conferência antes do piloto (D090), partes com banco: migrações (papel dono), Postgres e
Redis com o papel da aplicação e a prontidão da imobiliária do piloto pelo slug."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import piloto
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.models import Tenant, TenantMember, TenantRoute, WhatsAppAccount
from app.models.enums import MemberRole
from app.onboarding import SLUG_CHANNEL
from app.piloto import Level
from tests.conftest import TEST_DATABASE_MIGRATION_URL, TEST_DATABASE_URL
from tests.factories import create_user
from tests.integration.test_pipeline import keyring, setup_tenant  # noqa: F401 - fixture

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]


async def test_migrations_need_the_owner_role_and_match_head() -> None:
    (check,) = await piloto.check_migrations(TEST_DATABASE_MIGRATION_URL)
    assert check.level is Level.OK, check
    (denied,) = await piloto.check_migrations(TEST_DATABASE_URL)  # alembic_version é fechada
    assert denied.level is Level.FAIL
    (missing,) = await piloto.check_migrations(None)
    assert "DATABASE_MIGRATION_URL" in missing.detail


async def test_services_answer_with_the_application_role(settings: Settings) -> None:
    checks = await piloto.check_services(settings)
    assert [(c.name, c.level) for c in checks] == [("Postgres", Level.OK), ("Redis", Level.OK)]


async def test_unreachable_redis_is_a_failure_not_a_crash(settings: Settings) -> None:
    broken = settings.model_copy(update={"redis_url": "redis://localhost:1/0"})
    checks = {c.name: c for c in await piloto.check_services(broken)}
    assert checks["Redis"].level is Level.FAIL and checks["Postgres"].level is Level.OK


async def _pilot(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> tuple[uuid.UUID, str]:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    slug = f"piloto-{tenant_id.hex[:10]}"
    async with tenant_session(app_sessions, tenant_id) as session:
        session.add(TenantRoute(channel=SLUG_CHANNEL, external_id=slug, tenant_id=tenant_id))
    return tenant_id, slug


async def test_tenant_readiness_names_what_is_missing(
    settings: Settings, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, slug = await _pilot(app_sessions, ops_sessions, keyring)
    checks = {c.name: c for c in await piloto.check_tenant(settings, slug)}
    assert checks["situação"].level is Level.OK
    assert checks["catálogo"].level is Level.OK
    assert checks["número de WhatsApp"].level is Level.WARN  # vinculado, não marcado como teste
    assert checks["equipe"].level is Level.FAIL

    user_id = await create_user(app_sessions)
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(update(WhatsAppAccount).values(is_test_number=True))
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=MemberRole.CORRETOR,
                                 whatsapp_phone="5513998760002"))  # fmt: skip
    checks = {c.name: c for c in await piloto.check_tenant(settings, slug)}
    assert all(c.level is Level.OK for c in checks.values()), checks
    assert checks["número de WhatsApp"].detail == "chip de teste vinculado"


async def test_paused_suspended_and_unlinked_tenant(
    settings: Settings, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, slug = await _pilot(app_sessions, ops_sessions, keyring)
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(paused_at=datetime.now(UTC))
        )
    checks = {c.name: c for c in await piloto.check_tenant(settings, slug)}
    assert checks["situação"].level is Level.WARN and "pausado" in checks["situação"].detail

    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(status="suspended")
        )
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(update(WhatsAppAccount).values(access_token_enc=None))
    checks = {c.name: c for c in await piloto.check_tenant(settings, slug)}
    assert checks["situação"].level is Level.FAIL
    assert checks["número de WhatsApp"].level is Level.FAIL

    (unknown,) = await piloto.check_tenant(settings, "nao-existe-" + uuid.uuid4().hex[:6])
    assert unknown.level is Level.FAIL and "não encontrado" in unknown.detail


async def test_tenant_still_in_onboarding_is_a_warning(
    settings: Settings, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    """Em implantação o assistente não responde: testar o chip assim não mostra nada (D090)."""
    tenant_id, slug = await _pilot(app_sessions, ops_sessions, keyring)
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(status="onboarding")
        )
    checks = {c.name: c for c in await piloto.check_tenant(settings, slug)}
    assert checks["situação"].level is Level.WARN
    assert "não responde" in checks["situação"].detail
    assert "modo sombra" in checks["situação"].detail
