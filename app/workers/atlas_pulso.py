"""Pulso operacional do Atlas BPM (D134): contagens agregadas, sem dado pessoal.

Mesmo caminho de leitura do Cockpit (D122): papel da aplicação, lista de imobiliárias pela
política `tenant_operator_read` e números de cada uma em `tenant_session` (RLS). O resultado
**só tem somas por estado**: nenhum nome, id, telefone, e-mail, slug, endereço ou hash sai daqui.
É a diferença, na tela, entre a definição do processo (Atlas) e as instâncias reais (Pulso).
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from datetime import datetime
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.db import ping_database
from app.core.redis import ping_redis
from app.core.rls import global_session, tenant_session
from app.models import Conversation, Handoff, KitExpedicao, Tenant
from app.models.comercial import ComercialInteressado
from app.models.enums import HandoffStatus
from app.models.kit_fisico import KitFisicoOrder
from app.models.proposal import Proposal
from app.workers.operator_health import probe

FORMATO: Final = "atlas-pulso-v1"
CONTADORES: Final = (
    ("propostas", Proposal),
    ("kit_pedidos", KitFisicoOrder),
    ("expedicoes", KitExpedicao),
    ("interessados", ComercialInteressado),
)


async def _por_status(session: AsyncSession, model: Any) -> Counter[str]:
    rows = await session.execute(select(model.status, func.count()).group_by(model.status))
    return Counter({str(status): int(total) for status, total in rows.all()})


async def _da_imobiliaria(session: AsyncSession, now: datetime) -> dict[str, Counter[str]]:
    out: dict[str, Counter[str]] = {
        nome: await _por_status(session, model) for nome, model in CONTADORES
    }
    takeovers = await session.scalar(
        select(func.count()).select_from(Conversation).where(Conversation.muted_until > now)
    )
    abertas = await session.scalar(
        select(func.count()).select_from(Handoff).where(Handoff.status == HandoffStatus.OPEN)
    )
    out["conversas"] = Counter({"takeover_ativo": int(takeovers or 0)})
    out["passagens"] = Counter({"abertas": int(abertas or 0)})
    return out


async def _force_rls(session: AsyncSession) -> int:
    """Tabelas com `FORCE ROW LEVEL SECURITY` no catálogo do Postgres (leitura pública)."""
    total = await session.scalar(
        text("SELECT count(*) FROM pg_class WHERE relkind = 'r' AND relforcerowsecurity")
    )
    return int(total or 0)


async def coletar(
    *,
    sessions: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    redis: Redis,
    git_sha: str | None,
    probe_seconds: float,
    now: datetime,
    user_id: uuid.UUID | None,
) -> dict[str, Any]:
    postgres, redis_probe = await asyncio.gather(
        probe("postgres", lambda: ping_database(engine), probe_seconds),
        probe("redis", lambda: ping_redis(redis), probe_seconds),
    )
    base: dict[str, Any] = {
        "formato": FORMATO,
        "gerado_em": now.isoformat(timespec="seconds"),
        "versao_app": git_sha or None,
        "servicos": {
            "postgres": {"ok": postgres.ok, "latencia_ms": postgres.latency_ms},
            "redis": {"ok": redis_probe.ok, "latencia_ms": redis_probe.latency_ms},
        },
    }
    if not postgres.ok:
        return {**base, "disponivel": False}
    async with global_session(sessions, user_id=user_id) as session:
        tenants = list((await session.execute(select(Tenant))).scalars())
        force = await _force_rls(session)
    soma: dict[str, Counter[str]] = {}
    for tenant in tenants:
        async with tenant_session(sessions, tenant.id, user_id=user_id) as session:
            for chave, contagem in (await _da_imobiliaria(session, now)).items():
                soma.setdefault(chave, Counter()).update(contagem)
    return {
        **base,
        "disponivel": True,
        "imobiliarias": {
            "total": len(tenants),
            "por_status": dict(sorted(Counter(str(t.status) for t in tenants).items())),
            "por_modo": dict(sorted(Counter(str(t.tenant_mode) for t in tenants).items())),
        },
        "tabelas_force_rls": force,
        **{chave: dict(sorted(c.items())) for chave, c in sorted(soma.items())},
    }
