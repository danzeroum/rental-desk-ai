"""Migrações: modelos e banco sem divergência; ida e volta limpas."""

import uuid

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from tests.conftest import TEST_DATABASE_MIGRATION_URL, TEST_DATABASE_OPS_URL, TEST_DATABASE_URL

pytestmark = pytest.mark.integration


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("DATABASE_MIGRATION_URL", TEST_DATABASE_MIGRATION_URL)
    return Config("alembic.ini")


def test_models_match_migrations(alembic_config: Config) -> None:
    command.check(alembic_config)  # levanta erro se um modelo mudou sem migração


def test_channels_migration_goes_down_and_up_with_telegram_data(alembic_config: Config) -> None:
    """D061: o `downgrade` da 0015 apaga rotas e contatos do Telegram mesmo com FORCE RLS (o dono
    também passa pela política) e a volta para o `head` funciona com os dados que sobraram."""
    tenant_id, channel_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        ops.execute(
            "INSERT INTO tenant (id, name, slug) VALUES (%s, 'Migração Telegram', %s)",
            (tenant_id, f"t-{tenant_id.hex[:12]}"),
        )
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "INSERT INTO tenant_channel (id, tenant_id, channel) VALUES (%s, %s, 'telegram')",
            (channel_id, tenant_id),
        )
        app.execute(
            "INSERT INTO tenant_route (channel, external_id, tenant_id) "
            "VALUES ('telegram', %s, %s)",
            (str(channel_id), tenant_id),
        )
        app.execute(
            "INSERT INTO contact (tenant_id, channel, channel_id, external_user_id) "
            "VALUES (%s, 'telegram', %s, '900000555')",
            (tenant_id, channel_id),
        )
    command.downgrade(alembic_config, "0014")
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        left = ops.execute(
            "SELECT count(*) FROM tenant_route WHERE channel = 'telegram' AND tenant_id = %s",
            (tenant_id,),
        ).fetchone()
    assert left == (0,)
