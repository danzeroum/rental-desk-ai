"""Leitura dos fatos do Cockpit `/operador/saude` (D122).

Papel da aplicação (sem BYPASSRLS), como o `/operador` (RF23): a lista de imobiliárias vem
da política `tenant_operator_read`; os números de cada uma, de `tenant_session`. Os sinais de
erro crítico são os mesmos do RF23 (`app/workers/health.py`): fila de falhas, mensagem parada
há mais de 10 min e mensagem não entregue (`delivery_status = failed`, com hora).

Consumo (D124): só `decision_ledger` (D123), somado em SQL na janela de 30 dias, separado em
real e test-drive. Nenhum contador paralelo.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from app.core.db import ping_database
from app.core.logging import get_logger
from app.core.redis import ping_redis
from app.core.rls import global_session, tenant_session
from app.domain import metering
from app.domain import operator_health as oh
from app.domain import test_drive as td
from app.domain.decision_ledger import ELEVATED_OUTCOMES
from app.domain.health import STUCK_AFTER
from app.models import AuditLog, DataSnapshot, DecisionLedger, DemoLink, Message, Tenant
from app.models.enums import Direction, SnapshotStatus
from app.workers.health import dead_jobs_by_tenant

log = get_logger(__name__)

IMPORT_ERROR_EVENTS: Final = frozenset({"sheet_sync_failing", "calendar_feed_failing"})
"""Falhas de importação gravadas na trilha: planilha Google e calendário iCal (3+ seguidas)."""
FALLBACK_OUTCOMES: Final = tuple(sorted(str(o) for o in ELEVATED_OUTCOMES))
"""Recusa do validador e fallback: o numerador da taxa de fallback/recusa."""
METERING_WINDOW: Final = timedelta(days=metering.METERING_WINDOW_DAYS)


def _count_if(condition: ColumnElement[bool]) -> ColumnElement[int]:
    return func.count().filter(condition)


async def usage(session: AsyncSession, now: datetime) -> metering.TenantUsage:
    """Consumo da imobiliária da sessão: duas consultas agregadas no livro de decisões."""
    ledger = DecisionLedger
    recent = ledger.created_at > now - METERING_WINDOW
    totals = (
        await session.execute(
            select(
                ledger.is_test_drive, func.count(), _count_if(ledger.elevated_event.is_(True)),
                _count_if(ledger.validator_outcome.in_(FALLBACK_OUTCOMES)),
                _count_if(ledger.handoff_reason.is_not(None)),
                func.percentile_cont(0.95).within_group(ledger.latency_ms),
            ).where(recent).group_by(ledger.is_test_drive)
        )
    ).all()  # fmt: skip
    model = func.coalesce(ledger.llm_model, metering.NO_MODEL)
    tokens = (
        await session.execute(
            select(
                ledger.is_test_drive, model, func.count(),
                func.sum(ledger.tokens_in), func.sum(ledger.tokens_out),
            ).where(recent).group_by(ledger.is_test_drive, model)
        )
    ).all()  # fmt: skip
    sides: dict[bool, metering.Usage] = {}
    for drive, turns, elevated, fallback, handoffs, p95 in totals:
        models = tuple(
            metering.ModelTokens(str(name), int(n), int(t_in or 0), int(t_out or 0))
            for side, name, n, t_in, t_out in tokens
            if side is drive
        )
        sides[bool(drive)] = metering.Usage(
            turns=int(turns), elevated=int(elevated), fallback_or_rejected=int(fallback),
            handoffs=int(handoffs), p95_latency_ms=None if p95 is None else round(p95),
            models=models,
        )  # fmt: skip
    return metering.TenantUsage(
        real=sides.get(False, metering.Usage()), test_drive=sides.get(True, metering.Usage())
    )


async def probe(name: str, check: Callable[[], Awaitable[None]], limit: float) -> oh.Probe:
    started = time.perf_counter()
    try:
        async with asyncio.timeout(limit):
            await check()
    except Exception as exc:  # o motivo vai para o log; a tela só mostra "falhou"
        log.warning("cockpit_dependencia_falhou", check=name, error_type=type(exc).__name__)
        return oh.Probe(ok=False, latency_ms=None)
    return oh.Probe(ok=True, latency_ms=round((time.perf_counter() - started) * 1000))


async def _tenant_facts(
    session: AsyncSession, tenant: Tenant, *, now: datetime, dead_jobs: int
) -> tuple[oh.TenantFacts, int]:
    """Fatos de uma imobiliária e quantas falhas de importação ela teve na janela."""
    window = now - oh.RECENT_ERROR_WINDOW
    snapshot = (
        await session.get(DataSnapshot, tenant.active_snapshot_id)
        if tenant.active_snapshot_id
        else None
    )
    oldest_draft = await session.scalar(
        select(func.min(DataSnapshot.created_at)).where(DataSnapshot.status == SnapshotStatus.DRAFT)
    )
    last_activity = await session.scalar(select(func.max(Message.created_at)))
    stuck = await session.scalar(
        select(func.count()).select_from(Message).where(
            Message.direction == Direction.INBOUND, Message.processed_at.is_(None),
            Message.created_at < now - STUCK_AFTER,
        )
    )  # fmt: skip
    last_failure = await session.scalar(
        select(func.max(Message.delivery_status_at)).where(Message.delivery_status == "failed")
    )
    links = (
        await session.execute(
            select(
                DemoLink.expires_at, DemoLink.revoked_at, DemoLink.purged_at,
                DemoLink.messages_used, DemoLink.max_messages,
            ).where(DemoLink.tenant_id == tenant.id)
        )
    ).all()  # fmt: skip
    active = sum(
        td.link_status(now=now, expires_at=e, revoked_at=r, purged_at=p, used=u, limit=m)
        is td.LinkStatus.ACTIVE
        for e, r, p, u, m in links
    )
    import_errors = await session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.event_type.in_(IMPORT_ERROR_EVENTS), AuditLog.created_at > window
        )
    )  # fmt: skip
    facts = oh.TenantFacts(
        tenant_id=str(tenant.id), name=tenant.name, status=str(tenant.status),
        paused_at=tenant.paused_at,
        catalog_version=snapshot.version if snapshot else None,
        catalog_hash=snapshot.content_hash if snapshot else None,
        catalog_approved_at=snapshot.approved_at if snapshot else None,
        oldest_draft_at=oldest_draft, last_activity_at=last_activity,
        demos_active=active, demos_total=len(links),
        last_critical_error_at=last_failure,
        open_critical=int(stuck or 0) + dead_jobs,
        usage=await usage(session, now),
    )  # fmt: skip
    return facts, int(import_errors or 0)


async def collect(
    *,
    sessions: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    redis: Redis,
    git_sha: str | None,
    probe_seconds: float,
    now: datetime,
    user_id: uuid.UUID | None,
) -> tuple[oh.GlobalFacts, list[oh.TenantFacts]]:
    postgres, redis_probe = await asyncio.gather(
        probe("postgres", lambda: ping_database(engine), probe_seconds),
        probe("redis", lambda: ping_redis(redis), probe_seconds),
    )
    if not postgres.ok:  # sem banco não há o que listar; o bloco global mostra a falha
        return oh.GlobalFacts(postgres, redis_probe, git_sha, 0), []
    async with global_session(sessions, user_id=user_id) as session:
        tenants = list((await session.execute(select(Tenant).order_by(Tenant.name))).scalars())
    dead = await dead_jobs_by_tenant(redis) if redis_probe.ok else {}
    facts: list[oh.TenantFacts] = []
    import_errors = 0
    for tenant in tenants:
        async with tenant_session(sessions, tenant.id, user_id=user_id) as session:
            one, errors = await _tenant_facts(
                session, tenant, now=now, dead_jobs=dead.get(str(tenant.id), 0)
            )
        facts.append(one)
        import_errors += errors
    return oh.GlobalFacts(postgres, redis_probe, git_sha, import_errors), facts
