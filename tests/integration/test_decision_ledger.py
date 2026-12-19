"""Livro de decisões (D123) contra o banco real, o processador e o pipeline de verdade.

- desligado por padrão → 0 linhas; ligado → 1 linha por turno, com hash do catálogo, intenção,
  resultado do validador, códigos de imóvel e latência, sem dado pessoal;
- fail-open: o livro quebrado não muda a resposta; anti-fantasma: turno desfeito → 0 linhas;
- RLS por imobiliária e aplicação sem UPDATE/DELETE; expurgo em lotes (5 velhas + 2 novas,
  lote de 2); migração ida e volta; P95 do turno com o livro desligado e ligado (20 turnos).
"""

from __future__ import annotations

import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from redis.asyncio import Redis
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from structlog.testing import capture_logs

from app.adapters.fake_llm import FakeLLM
from app.adapters.whatsapp import GatewayError
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.models import DataSnapshot, DecisionLedger, Tenant
from app.workers.decision_ledger import DecisionLedgerWriter, purge_expired
from tests.conftest import (
    TEST_DATABASE_MIGRATION_URL,
    TEST_DATABASE_URL,
    make_settings,
)
from tests.factories import create_tenant
from tests.integration.test_pipeline import GUEST, World, keyring, redis, setup_tenant

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
__all__ = ["keyring", "redis"]  # fixtures reaproveitadas do teste do pipeline


async def _rows(app: Sessions, tenant_id: uuid.UUID) -> list[DecisionLedger]:
    async with tenant_session(app, tenant_id) as session:
        query = select(DecisionLedger).order_by(DecisionLedger.created_at)
        return list((await session.execute(query)).scalars())


async def _world(
    app: Sessions, ops: Sessions, redis: Redis, keyring: Keyring, *, ledger: bool
) -> tuple[World, uuid.UUID, str]:
    tenant_id, pnid = await setup_tenant(app, ops, keyring)
    world = World(app, redis, keyring, FakeLLM())
    if ledger:
        world.processor.ledger = DecisionLedgerWriter(app)
    return world, tenant_id, pnid


def test_disabled_by_default() -> None:
    assert make_settings().decision_ledger_enabled is False
    assert Settings.model_fields["decision_ledger_retention_days"].default == 180


async def test_off_writes_nothing(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring, ledger=False)
    assert (await world.say(pnid, "Casa para 12 no Réveillon com piscina")).handled
    assert await _rows(app_sessions, tenant_id) == []


async def test_on_writes_one_sanitized_row_per_turn(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring, ledger=True)
    await world.say(pnid, "Casa para 12 no Réveillon com piscina, meu CPF 123.456.789-09")
    (row,) = await _rows(app_sessions, tenant_id)
    async with tenant_session(app_sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        snapshot = await session.get(DataSnapshot, tenant.active_snapshot_id)
    assert snapshot is not None
    assert row.catalog_hash == snapshot.content_hash and row.snapshot_version == snapshot.version
    assert row.intent == "search" and row.rule_applied == "search"
    assert row.validator_outcome == "approved" and row.elevated_event is False
    assert row.elevated_details is None and row.handoff_reason is None
    assert row.property_codes == ["CASA06", "CASA01", "CASA10"]
    assert row.latency_ms is not None and row.latency_ms >= 0
    assert row.is_test_drive is False and row.prompt_version == "extracao-v1"
    assert row.tokens_in >= 0 and len(row.correlation_id) == 36
    dump = str({c.name: getattr(row, c.name) for c in DecisionLedger.__table__.columns})
    for leaked in (GUEST, "Ana", "Souza", "123.456.789-09", "Réveillon", "piscina"):
        assert leaked not in dump, leaked

    await world.say(pnid, "Gostei da primeira, quero a primeira")
    rows = await _rows(app_sessions, tenant_id)
    assert len(rows) == 2
    assert rows[1].handoff_reason == "choose" and rows[1].elevated_event is True
    assert rows[1].elevated_details is not None
    assert rows[1].elevated_details["handoff_reason"] == "choose"


async def test_fail_open_keeps_the_reply(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring, ledger=False)

    def broken(**_: Any) -> Any:
        raise RuntimeError("banco do livro fora")

    world.processor.ledger = DecisionLedgerWriter(broken)  # type: ignore[arg-type]
    with capture_logs() as logs:
        outcome = await world.say(pnid, "Casa para 12 no Réveillon com piscina")
    assert outcome.handled and len(world.gateway.sent) == 1
    assert "(CASA06)" in world.gateway.sent[0].body
    assert await _rows(app_sessions, tenant_id) == []
    (failure,) = [e for e in logs if e["event"] == "decision_ledger_falhou"]
    print(f"\n[fail-open] {failure}")  # noqa: T201
    assert failure["error_type"] == "RuntimeError" and "banco do livro fora" not in str(failure)
    assert GUEST not in str(logs)


async def test_anti_phantom_rollback_writes_nothing(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring, ledger=True)
    world.gateway.fail_with = GatewayError("Meta fora", retryable=True, status=503)
    with pytest.raises(GatewayError):
        await world.say(pnid, "Casa para 12 no Réveillon com piscina")
    assert await _rows(app_sessions, tenant_id) == []

    world.gateway.fail_with = None
    original = world.processor._save

    async def save_fails_on_commit(*args: Any, processed: bool) -> None:
        if processed:
            raise RuntimeError("commit final falhou")
        await original(*args, processed=processed)

    world.processor._save = save_fails_on_commit  # type: ignore[method-assign,assignment]
    with pytest.raises(RuntimeError, match="commit final"):
        tenant, conversation = await world.conversation()
        await world.processor.process(tenant, conversation)
    assert await _rows(app_sessions, tenant_id) == []


async def test_rls_isolation_and_no_update_or_delete(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_a, pnid = await _world(app_sessions, ops_sessions, redis, keyring, ledger=True)
    await world.say(pnid, "Casa para 12 no Réveillon com piscina")
    tenant_b = await create_tenant(ops_sessions, "Livro B")
    async with tenant_session(app_sessions, tenant_b) as session:
        seen = await session.scalar(select(func.count()).select_from(DecisionLedger))
    assert seen == 0  # B não enxerga a linha de A
    with pytest.raises(ProgrammingError):  # WITH CHECK: B não grava linha de A
        async with tenant_session(app_sessions, tenant_b) as session:
            session.add(DecisionLedger(tenant_id=tenant_a, correlation_id="x",
                                       validator_outcome="skipped"))  # fmt: skip
    for statement in ("UPDATE decision_ledger SET intent = 'x'", "DELETE FROM decision_ledger"):
        with pytest.raises(ProgrammingError, match="permission denied"):
            async with tenant_session(app_sessions, tenant_a) as session:
                await session.execute(text(statement))
    assert len(await _rows(app_sessions, tenant_a)) == 1


async def test_batched_purge(
    app_sessions: Sessions, ops_sessions: Sessions, ops_engine: AsyncEngine
) -> None:
    tenant_id = await create_tenant(ops_sessions, "Livro Expurgo")
    now = datetime.now(UTC)
    async with ops_sessions() as session, session.begin():
        for days in (400, 300, 250, 200, 181, 179, 1):
            session.add(DecisionLedger(
                tenant_id=tenant_id, correlation_id=f"d{days}", validator_outcome="skipped",
                created_at=now - timedelta(days=days),
            ))  # fmt: skip
    deletes: list[int] = []

    def count_deletes(_c: Any, _cur: Any, statement: str, *_a: Any) -> None:
        if statement.lstrip().startswith("DELETE FROM decision_ledger"):
            deletes.append(1)

    event.listen(ops_engine.sync_engine, "before_cursor_execute", count_deletes)
    try:
        purged = await purge_expired(
            ops_engine, now=now, retention_days=180, batch_size=2, batch_pause_seconds=0.0
        )
    finally:
        event.remove(ops_engine.sync_engine, "before_cursor_execute", count_deletes)
    left = sorted(r.correlation_id for r in await _rows(app_sessions, tenant_id))
    print(f"\n[expurgo] apagadas={purged} lotes={len(deletes)} restantes={left}")  # noqa: T201
    assert left == ["d1", "d179"]
    assert purged >= 5 and len(deletes) >= 3  # 2 + 2 + 1: um commit por lote


async def test_p95_turn_latency_off_vs_on(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    async def p95(ledger: bool) -> float:
        world, _, pnid = await _world(app_sessions, ops_sessions, redis, keyring, ledger=ledger)
        timings: list[float] = []
        for i in range(20):
            started = time.perf_counter()
            await world.say(pnid, "Casa para 6 pessoas" if i % 2 else "Quero ver a primeira")
            timings.append((time.perf_counter() - started) * 1000)
        return statistics.quantiles(timings, n=20)[-1]

    await p95(ledger=False)  # aquecimento (conexões, caches de import)
    off, on = await p95(ledger=False), await p95(ledger=True)
    delta = on - off
    print(f"\n[P95] desligado={off:.1f} ms ligado={on:.1f} ms delta={delta:+.1f} ms")  # noqa: T201
    assert delta < 200, "gravação síncrona cara demais: mover para fila (ver D123)"


def test_migration_goes_down_and_up_with_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_MIGRATION_URL", TEST_DATABASE_MIGRATION_URL)
    config = Config("alembic.ini")
    tenant_id = uuid.uuid4()
    ops_url = TEST_DATABASE_URL.replace("rentaldesk_app:app_pw", "rentaldesk_ops:ops_pw")
    with psycopg.connect(ops_url, autocommit=True) as ops:
        ops.execute(
            "INSERT INTO tenant (id, name, slug) VALUES (%s, 'Livro Migração', %s)",
            (tenant_id, f"t-{tenant_id.hex[:12]}"),
        )
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "INSERT INTO decision_ledger (tenant_id, correlation_id, validator_outcome,"
            " property_codes) VALUES (%s, 'm1', 'approved', '[\"CASA01\"]')",
            (tenant_id,),
        )
        with pytest.raises(psycopg.errors.CheckViolation), app.transaction():
            app.execute(
                "INSERT INTO decision_ledger (tenant_id, correlation_id, validator_outcome)"
                " VALUES (%s, 'm2', 'talvez')",
                (tenant_id,),
            )
    command.downgrade(config, "0027")
    with psycopg.connect(ops_url) as ops:
        gone = ops.execute("SELECT to_regclass('public.decision_ledger')").fetchone()
    assert gone == (None,)
    command.upgrade(config, "head")
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "INSERT INTO decision_ledger (tenant_id, correlation_id, validator_outcome)"
            " VALUES (%s, 'm3', 'skipped')",
            (tenant_id,),
        )
        forced = app.execute(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'decision_ledger'"
        ).fetchone()
    assert forced == (True,)
