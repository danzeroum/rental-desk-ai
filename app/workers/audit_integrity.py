"""Carregador do verificador da corrente do `audit_log` (D121).

Lê os elos em ordem (`tenant_id`, `seq`), em lotes, com os campos já no texto do Postgres
(`payload::text`, `to_char` do instante em UTC) e entrega ao domínio puro
(`app.domain.audit_integrity`), que recalcula cada hash. Payload só é relido para os elos
quebrados, e só para achar quem agiu, que sai mascarado (`actor_mask`).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence
from typing import Final

from sqlalchemy import ColumnElement, Text, cast, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import audit_integrity as integrity
from app.models import AuditLog, Tenant
from app.workers.lgpd_dossier import actor_id, actor_labels

BATCH_SIZE: Final = 1000
UTC_FORMAT: Final = 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'


def _created_utc() -> ColumnElement[str]:
    return func.to_char(func.timezone(literal("UTC"), AuditLog.created_at), UTC_FORMAT)


async def tenant_ids(session: AsyncSession) -> list[uuid.UUID]:
    """Todas as imobiliárias visíveis à sessão (o papel de operações enxerga todas)."""
    return list(await session.scalars(select(Tenant.id).order_by(Tenant.id)))


async def _links(
    session: AsyncSession, tenant_id: uuid.UUID, batch_size: int
) -> AsyncIterator[integrity.ChainLink]:
    query = (
        select(
            AuditLog.seq, cast(AuditLog.conversation_id, Text), AuditLog.event_type,
            AuditLog.snapshot_hash, cast(AuditLog.payload, Text), _created_utc(),
            AuditLog.prev_hash, AuditLog.hash,
        )
        .where(AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.seq)
        .execution_options(yield_per=batch_size)
    )  # fmt: skip
    rows = await session.stream(query)
    async for seq, conversation, event, snapshot, payload, created, prev, digest in rows:
        yield integrity.ChainLink(
            tenant_id=str(tenant_id), seq=int(seq), conversation_id=conversation,
            event_type=event, snapshot_hash=snapshot, payload_text=payload,
            created_utc=created, prev_hash=bytes(prev), hash=bytes(digest),
        )  # fmt: skip


async def _actor_roles(
    session: AsyncSession, broken: Sequence[integrity.BrokenLink]
) -> dict[tuple[str, int], str | None]:
    if not broken:
        return {}
    keys = [(uuid.UUID(b.tenant_id), b.seq) for b in broken]
    rows = (
        await session.execute(
            select(AuditLog.tenant_id, AuditLog.seq, AuditLog.payload).where(
                tuple_(AuditLog.tenant_id, AuditLog.seq).in_(keys)
            )
        )
    ).all()
    actors = {(str(t), int(s)): actor_id(p) for t, s, p in rows}
    labels = await actor_labels(session, {a for a in actors.values() if a is not None})
    return {key: labels.get(a) if a else None for key, a in actors.items()}


async def verify(
    session: AsyncSession,
    tenants: Sequence[uuid.UUID],
    *,
    batch_size: int = BATCH_SIZE,
) -> integrity.ChainReport:
    """Confere a corrente de cada imobiliária de `tenants` (sessão que enxerga os elos dela)."""
    verifier = integrity.ChainVerifier()
    for tenant_id in tenants:
        verifier.start_tenant(str(tenant_id))
        async for link in _links(session, tenant_id, batch_size):
            verifier.feed(link)
    report = verifier.report()
    return report.relabel(await _actor_roles(session, report.broken_links))
