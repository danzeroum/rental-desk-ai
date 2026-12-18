"""Migrações: modelos e banco sem divergência; ida e volta limpas."""

import uuid
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from tests.conftest import TEST_DATABASE_MIGRATION_URL, TEST_DATABASE_OPS_URL, TEST_DATABASE_URL
from tests.factories import create_tenant, create_user, seed_tenant_data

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


def test_app_sessions_migration_goes_down_and_up_with_data(alembic_config: Config) -> None:
    """D098: a 0024 desce para a 0023 com sessões, aparelhos, plantão e `client_id` gravados
    (FORCE RLS nas tabelas novas) e sobe de novo; as tabelas voltam com RLS forçado."""
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        ops.execute(
            "INSERT INTO tenant (id, name, slug) VALUES (%s, 'Migração App', %s)",
            (tenant_id, f"t-{tenant_id.hex[:12]}"),
        )
        ops.execute(
            "INSERT INTO app_user (id, email, display_name) VALUES (%s, %s, 'Pessoa')",
            (user_id, f"{user_id.hex[:10]}@exemplo.com.br"),
        )
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "INSERT INTO tenant_member (tenant_id, user_id, role, duty_status) "
            "VALUES (%s, %s, 'corretor', 'pausa')",
            (tenant_id, user_id),
        )
        app.execute(
            "INSERT INTO app_session (tenant_id, user_id, family_id, secret_hash, expires_at) "
            "VALUES (%s, %s, gen_random_uuid(), %s, now() + interval '30 days')",
            (tenant_id, user_id, uuid.uuid4().hex * 2),
        )
        app.execute(
            "INSERT INTO app_device (tenant_id, user_id, platform, token_hash, token_cipher) "
            "VALUES (%s, %s, 'android', %s, '\\x00')",
            (tenant_id, user_id, uuid.uuid4().hex * 2),
        )
    command.downgrade(alembic_config, "0023")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        tables = ops.execute(
            "SELECT count(*) FROM pg_class WHERE relname IN ('app_session', 'app_device')"
        ).fetchone()
        columns = ops.execute(
            "SELECT count(*) FROM information_schema.columns WHERE "
            "(table_name, column_name) IN (('tenant_member', 'duty_status'), "
            "('message', 'client_id'), ('block', 'note'))"
        ).fetchone()
    assert tables == (0,)
    assert columns == (0,)
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        forced = ops.execute(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname IN ('app_session', 'app_device') ORDER BY relname"
        ).fetchall()
        duty = ops.execute(
            "SELECT duty_status FROM tenant_member WHERE user_id = %s", (user_id,)
        ).fetchone()
    assert forced == [("app_device", True, True), ("app_session", True, True)]
    assert duty == ("online",)


async def test_media_and_address_migration_goes_down_and_up_with_data(
    alembic_config: Config, app_sessions: Any, ops_sessions: Any
) -> None:
    """D101: a 0025 desce para a 0024 com imagem registrada e endereço preenchido (FORCE RLS na
    tabela nova: o dono também passa pela política) e sobe de novo, com RLS forçado."""
    tenant_id = await create_tenant(ops_sessions, "Migração Mídia")
    await seed_tenant_data(app_sessions, tenant_id, await create_user(app_sessions))
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "UPDATE property SET address = 'Rua das Flores, 123', postal_code = '11680-000' "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        media = app.execute(
            "SELECT count(*) FROM conversation_media WHERE tenant_id = %s", (tenant_id,)
        ).fetchone()
    assert media == (1,)
    command.downgrade(alembic_config, "0024")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        tables = ops.execute(
            "SELECT count(*) FROM pg_class WHERE relname = 'conversation_media'"
        ).fetchone()
        columns = ops.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'property' "
            "AND column_name IN ('address', 'postal_code')"
        ).fetchone()
    assert tables == (0,)
    assert columns == (0,)
    command.upgrade(alembic_config, "0025")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        forced = ops.execute(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'conversation_media'"
        ).fetchone()
        policies = ops.execute(
            "SELECT count(*) FROM pg_policies WHERE tablename = 'conversation_media'"
        ).fetchone()
    assert forced == (True, True)
    assert policies == (1,)
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(uuid.uuid4()),))
        assert app.execute("SELECT count(*) FROM conversation_media").fetchone() == (0,)


def test_test_drive_migration_expires_legacy_links(alembic_config: Config) -> None:
    """D106: os links do kit antigo (sem imobiliária) ganham os padrões novos e vencem na hora,
    já marcados como expurgados, antes de qualquer NOT NULL. Nenhum é apagado."""
    link_id = uuid.uuid4()
    command.downgrade(alembic_config, "0025")
    try:
        with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
            ops.execute(
                "INSERT INTO demo_link (id, token_hash, label) VALUES (%s, %s, 'kit antigo')",
                (link_id, uuid.uuid4().hex * 2),
            )
    finally:
        command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        row = ops.execute(
            "SELECT tenant_id, mode, max_messages, messages_used, expires_at <= now(), "
            "purged_at IS NOT NULL, label FROM demo_link WHERE id = %s",
            (link_id,),
        ).fetchone()
        ops.execute("DELETE FROM demo_link WHERE id = %s", (link_id,))
    assert row == (None, "cliente", 200, 0, True, True, "kit antigo")


async def test_summary_snapshot_migration_goes_down_and_up_with_data(
    alembic_config: Config, ops_sessions: Any
) -> None:
    """D119: a 0027 desce para a 0026 com um resumo congelado gravado (a coluna sai, o link
    fica) e sobe de novo; links sem retrato voltam com `NULL` (a tela diz "indisponível"),
    e o FORCE RLS de `demo_link` continua valendo para a linha com retrato."""
    tenant_id, frozen_id, plain_id = (
        await create_tenant(ops_sessions, "Migração Resumo"),
        *(uuid.uuid4() for _ in range(2)),
    )
    insert = (
        "INSERT INTO demo_link (id, tenant_id, token_hash, label, mode, expires_at, "
        "max_messages, purged_at{extra}) VALUES (%s, %s, %s, 'resumo', 'cliente', now(), 200, "
        "now(){value})"
    )
    summary = '{"resumo": {"versao": 1, "sessoes": {"visitantes": 2}}}'
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        ops.execute(
            insert.format(extra=", summary_snapshot", value=", %s::jsonb"),
            (frozen_id, tenant_id, uuid.uuid4().hex * 2, summary),
        )
    command.downgrade(alembic_config, "0026")
    try:
        with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
            column = ops.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'demo_link' AND column_name = 'summary_snapshot'"
            ).fetchone()
            kept = ops.execute(
                "SELECT count(*) FROM demo_link WHERE id = %s", (frozen_id,)
            ).fetchone()
            ops.execute(
                insert.format(extra="", value=""), (plain_id, tenant_id, uuid.uuid4().hex * 2)
            )
        assert column == (0,)
        assert kept == (1,)
    finally:
        command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        rows = ops.execute(
            "SELECT id, summary_snapshot FROM demo_link WHERE id IN (%s, %s)",
            (frozen_id, plain_id),
        ).fetchall()
        ops.execute(
            "UPDATE demo_link SET summary_snapshot = %s::jsonb WHERE id = %s", (summary, plain_id)
        )
        forced = ops.execute(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'demo_link'"
        ).fetchone()
    assert dict(rows) == {frozen_id: None, plain_id: None}
    assert forced == (True,)
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(uuid.uuid4()),))
        assert app.execute(
            "SELECT count(*) FROM demo_link WHERE id = %s", (plain_id,)
        ).fetchone() == (0,)  # outra imobiliária não vê o retrato
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        assert app.execute(
            "SELECT summary_snapshot -> 'resumo' -> 'sessoes' ->> 'visitantes' FROM demo_link "
            "WHERE id = %s",
            (plain_id,),
        ).fetchone() == ("2",)
