"""Manutenção do modo `unidade_quarto` e dos custos (D135), sempre com o papel de operações.

- `purge_expired`: expurgo por idade (D048, `RETENTION_DAYS`, padrão 180 dias) de
  `qr_telemetry_events`, `cost_events` e `atribuicao_eventos` (D136). As três tabelas são
  append-only para a aplicação
  (`rentaldesk_app` não tem UPDATE/DELETE/TRUNCATE): o expurgo roda no scheduler com
  `rentaldesk_ops`, em lotes, um commit por lote — o mesmo padrão do livro de decisões (D123).
- `refresh_freshness`: recalcula a coluna `freshness_ok` dos vínculos de parceiros (DMN-07) para o
  Pulso e o painel. A página pública nunca confia nesta coluna sozinha: o domínio recalcula a
  janela de 24 h na hora, e `freshness_ok = false` só pode rebaixar o selo, nunca promovê-lo.
  Vínculo com falha seguida no iCal (D136) fica rebaixado mesmo dentro da janela, a não ser que
  uma confirmação humana (`OK HOJE`/`AGENDA OK`) seja mais nova que a última leitura válida.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.logging import get_logger
from app.domain import dmn07_frescor

log = get_logger(__name__)

PURGE_EVERY_SECONDS: Final = 3600
FRESHNESS_EVERY_SECONDS: Final = 600
BATCH_PAUSE_SECONDS: Final = 0.05

# Nomes fixos (nenhum vem de entrada): tabela → instrução de expurgo em lote.
_PURGES: Final[dict[str, TextClause]] = {
    "qr_telemetry_events": text(
        "DELETE FROM qr_telemetry_events WHERE id IN ("
        " SELECT id FROM qr_telemetry_events WHERE occurred_at < :cutoff"
        " ORDER BY occurred_at LIMIT :batch_size)"
    ),
    "cost_events": text(
        "DELETE FROM cost_events WHERE id IN ("
        " SELECT id FROM cost_events WHERE created_at < :cutoff"
        " ORDER BY created_at LIMIT :batch_size)"
    ),
    "atribuicao_eventos": text(
        "DELETE FROM atribuicao_eventos WHERE id IN ("
        " SELECT id FROM atribuicao_eventos WHERE created_at < :cutoff"
        " ORDER BY created_at LIMIT :batch_size)"
    ),
}
_FRESHNESS: Final = text(
    "UPDATE partner_curated_links p SET freshness_ok = c.fresco"
    " FROM (SELECT id, (last_freshness_at IS NOT NULL AND last_freshness_at >= :inicio"
    "   AND last_freshness_at <= :fim AND (ical_consecutive_failures = 0"
    "   OR last_freshness_at > COALESCE(ical_last_success_at, '-infinity'::timestamptz)))"
    "   AS fresco FROM partner_curated_links) c"
    " WHERE p.id = c.id AND p.freshness_ok IS DISTINCT FROM c.fresco"
)


async def _purge_table(
    ops_engine: AsyncEngine, statement: TextClause, cutoff: datetime, batch_size: int,
    pause: float,
) -> int:  # fmt: skip
    total = 0
    while True:
        async with ops_engine.begin() as conn:  # um commit por lote
            result = await conn.execute(statement, {"cutoff": cutoff, "batch_size": batch_size})
        deleted = int(result.rowcount or 0)
        total += deleted
        if deleted < batch_size:
            return total
        await asyncio.sleep(pause)


async def purge_expired(
    ops_engine: AsyncEngine,
    *,
    now: datetime,
    retention_days: int,
    batch_size: int,
    batch_pause_seconds: float = BATCH_PAUSE_SECONDS,
) -> dict[str, int]:
    """Apaga, por tabela, as linhas mais velhas que `now - retention_days`; devolve a contagem."""
    cutoff = now - timedelta(days=retention_days)
    apagadas: dict[str, int] = {}
    for tabela, statement in _PURGES.items():
        apagadas[tabela] = await _purge_table(
            ops_engine, statement, cutoff, batch_size, batch_pause_seconds
        )
    if any(apagadas.values()):
        log.info("unidade_quarto_expurgado", dias=retention_days, **apagadas)
    return apagadas


async def refresh_freshness(ops_engine: AsyncEngine, *, now: datetime) -> int:
    """DMN-07: `freshness_ok` só é verdadeiro dentro da janela (e sem data no futuro)."""
    params = {
        "inicio": now - dmn07_frescor.JANELA,
        "fim": now + dmn07_frescor.TOLERANCIA_RELOGIO,
    }
    async with ops_engine.begin() as conn:
        result = await conn.execute(_FRESHNESS, params)
    return int(result.rowcount or 0)
