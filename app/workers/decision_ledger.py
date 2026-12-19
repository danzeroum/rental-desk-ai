"""Gravação e expurgo do livro de decisões (D123).

- `DecisionLedgerWriter.record`: chamado pelo processador **depois** do commit do turno, numa
  transação própria (`tenant_session`, papel da aplicação). Fail-open: qualquer erro vira um
  log estruturado sem dado pessoal e o atendimento segue como se o livro não existisse.
- `purge_expired`: expurgo por idade em lotes (`DELETE ... WHERE id IN (SELECT ... LIMIT)`),
  um commit por lote e uma pausa curta entre lotes para não segurar o banco. Roda no
  scheduler com o papel de operações (a aplicação não tem DELETE nesta tabela).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain.decision_ledger import DecisionRecord
from app.models import DataSnapshot, DecisionLedger

log = get_logger(__name__)

PURGE_EVERY_SECONDS: Final = 3600
BATCH_PAUSE_SECONDS: Final = 0.05
_PURGE_BATCH: Final = text(
    "DELETE FROM decision_ledger WHERE id IN ("
    " SELECT id FROM decision_ledger WHERE created_at < :cutoff"
    " ORDER BY created_at LIMIT :batch_size)"
)


class DecisionLedgerWriter:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def record(self, tenant_id: uuid.UUID, record: DecisionRecord) -> bool:
        """Grava a linha; devolve `False` (e só registra no log) se qualquer coisa falhar."""
        try:
            async with tenant_session(self.sessions, tenant_id) as session:
                version = (
                    await session.scalar(
                        select(DataSnapshot.version).where(DataSnapshot.id == record.snapshot_id)
                    )
                    if record.snapshot_id is not None
                    else None
                )
                session.add(_row(tenant_id, record, version))
        except Exception as exc:  # fail-open: o livro nunca derruba o atendimento
            log.warning(
                "decision_ledger_falhou",
                error_type=type(exc).__name__,
                correlation_id=record.correlation_id,
            )
            return False
        return True


def _row(tenant_id: uuid.UUID, record: DecisionRecord, version: int | None) -> DecisionLedger:
    return DecisionLedger(
        tenant_id=tenant_id, correlation_id=record.correlation_id,
        is_test_drive=record.is_test_drive, snapshot_version=version,
        catalog_hash=record.catalog_hash, intent=record.intent,
        rule_applied=record.rule_applied, validator_outcome=str(record.validator_outcome),
        handoff_reason=record.handoff_reason, llm_model=record.llm_model,
        prompt_version=record.prompt_version, tokens_in=record.tokens_in,
        tokens_out=record.tokens_out, latency_ms=record.latency_ms,
        property_codes=list(record.property_codes), elevated_event=record.elevated_event,
        elevated_details=record.elevated_details,
    )  # fmt: skip


async def purge_expired(
    ops_engine: AsyncEngine,
    *,
    now: datetime,
    retention_days: int,
    batch_size: int,
    batch_pause_seconds: float = BATCH_PAUSE_SECONDS,
) -> int:
    """Apaga, em lotes de `batch_size`, as linhas com `created_at` anterior a `now - dias`."""
    cutoff = now - timedelta(days=retention_days)
    total = 0
    while True:
        async with ops_engine.begin() as conn:  # um commit por lote
            result = await conn.execute(_PURGE_BATCH, {"cutoff": cutoff, "batch_size": batch_size})
        deleted = int(result.rowcount or 0)
        total += deleted
        if deleted < batch_size:
            break
        await asyncio.sleep(batch_pause_seconds)
    if total:
        log.info("decision_ledger_expurgado", linhas=total, dias=retention_days)
    return total
