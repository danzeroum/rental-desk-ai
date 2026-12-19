"""Leitura do livro de decisões para a página Atividade do Atendimento (D127).

Só lê `decision_ledger` (migração 0028), sempre numa sessão de imobiliária (RLS) e com o
filtro explícito por `tenant_id`. Lê apenas as colunas que os indicadores usam: hora, resultado
do validador, motivo de passagem e códigos de imóvel. Nada de texto, contato ou detalhe elevado.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.activity import ActivitySummary, LedgerTurn, summarize
from app.models import DecisionLedger


@dataclass(frozen=True, slots=True)
class Activity:
    summary: ActivitySummary
    test_drive_turns: int


async def load_activity(
    session: AsyncSession, tenant_id: uuid.UUID, window: tuple[datetime, datetime]
) -> Activity:
    """Indicadores dos turnos reais em `[início, fim)` e a contagem à parte do test-drive."""
    start, end = window
    in_window = (
        DecisionLedger.tenant_id == tenant_id,
        DecisionLedger.created_at >= start,
        DecisionLedger.created_at < end,
    )
    rows = await session.execute(
        select(
            DecisionLedger.created_at,
            DecisionLedger.validator_outcome,
            DecisionLedger.handoff_reason,
            DecisionLedger.property_codes,
        ).where(*in_window, DecisionLedger.is_test_drive.is_(False))
    )
    turns = (
        LedgerTurn(
            created_at=row.created_at,
            validator_outcome=row.validator_outcome,
            handoff_reason=row.handoff_reason,
            property_codes=tuple(str(c) for c in row.property_codes or ()),
        )
        for row in rows
    )
    summary = summarize(turns)
    test_drive = await session.scalar(
        select(func.count()).where(*in_window, DecisionLedger.is_test_drive.is_(True))
    )
    return Activity(summary, int(test_drive or 0))
