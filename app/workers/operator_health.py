"""Leitura dos fatos do Cockpit `/operador/saude` (D122).

Papel da aplicação (sem BYPASSRLS), como o `/operador` (RF23): a lista de imobiliárias vem
da política `tenant_operator_read`; os números de cada uma, de `tenant_session`. Os sinais de
erro crítico são os mesmos do RF23 (`app/workers/health.py`): fila de falhas, mensagem parada
há mais de 10 min e mensagem não entregue (`delivery_status = failed`, com hora).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.db import ping_database
from app.core.logging import get_logger
from app.core.redis import ping_redis
from app.core.rls import global_session, tenant_session
from app.domain import operator_health as oh
from app.domain import test_drive as td
from app.domain.health import STUCK_AFTER
from app.models import AuditLog, DataSnapshot, DemoLink, Message, Tenant
from app.models.enums import Direction, SnapshotStatus
from app.workers.health import dead_jobs_by_tenant

log = get_logger(__name__)

IMPORT_ERROR_EVENTS: Final = frozenset({"sheet_sync_failing", "calendar_feed_failing"})
"""Falhas de importação gravadas na trilha: planilha Google e calendário iCal (3+ seguidas)."""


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
