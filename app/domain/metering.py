"""Consumo (metering) do Cockpit `/operador/saude` (D124), só a partir do livro de decisões.

Puro, sem I/O: recebe agregados já somados em SQL sobre `decision_ledger` (D123) — a fonte
única de consumo; nada de contador paralelo — e devolve o bloco `consumo` do formato
`operador-saude/1`. Turnos reais (`is_test_drive = false`) e de test-drive ficam separados.

O alerta de fallback/recusa só vale com amostra mínima de turnos reais
(`MIN_REAL_TURNS`): abaixo disso é `amostra_insuficiente`, e com zero turnos não há divisão.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final

METERING_WINDOW_DAYS: Final = 30
FALLBACK_WARN_PCT: Final = 5.0
FALLBACK_CRIT_PCT: Final = 10.0
MIN_REAL_TURNS: Final = 20
NO_MODEL: Final = "sem modelo"
"""Turnos sem chamada ao LLM (resposta só de template, LLM fora do ar)."""


class FallbackLevel(StrEnum):
    OK = "ok"
    WARN = "atencao"
    CRIT = "critico"
    LOW_SAMPLE = "amostra_insuficiente"


@dataclass(frozen=True)
class ModelTokens:
    model: str
    turns: int
    tokens_in: int
    tokens_out: int


@dataclass(frozen=True)
class Usage:
    """Agregado de uma janela: um lado (real ou test-drive) de uma imobiliária."""

    turns: int = 0
    elevated: int = 0
    fallback_or_rejected: int = 0
    handoffs: int = 0
    p95_latency_ms: int | None = None
    models: tuple[ModelTokens, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class TenantUsage:
    real: Usage = field(default_factory=Usage)
    test_drive: Usage = field(default_factory=Usage)


def pct(part: int, whole: int) -> float | None:
    """Percentual com uma casa; `None` sem turnos (nunca divide por zero)."""
    if whole <= 0:
        return None
    return round(100 * part / whole, 1)


def fallback_level(real: Usage) -> FallbackLevel:
    """Atenção a partir de 5 %, crítico a partir de 10 %, só com 20+ turnos reais."""
    if real.turns < MIN_REAL_TURNS:
        return FallbackLevel.LOW_SAMPLE
    rate = pct(real.fallback_or_rejected, real.turns) or 0.0
    if rate >= FALLBACK_CRIT_PCT:
        return FallbackLevel.CRIT
    if rate >= FALLBACK_WARN_PCT:
        return FallbackLevel.WARN
    return FallbackLevel.OK


def merge_models(groups: Iterable[Iterable[ModelTokens]]) -> tuple[ModelTokens, ...]:
    """Soma por modelo, em ordem de tokens (entrada + saída) decrescente, depois por nome."""
    totals: dict[str, list[int]] = {}
    for group in groups:
        for m in group:
            acc = totals.setdefault(m.model, [0, 0, 0])
            acc[0] += m.turns
            acc[1] += m.tokens_in
            acc[2] += m.tokens_out
    merged = (ModelTokens(name, t, i, o) for name, (t, i, o) in totals.items())
    return tuple(sorted(merged, key=lambda m: (-(m.tokens_in + m.tokens_out), m.model)))


def merge(usages: Sequence[Usage]) -> Usage:
    """Soma de vários lados. A P95 somada não existe: fica a pior P95 (`p95_latency_ms`)."""
    p95s = [u.p95_latency_ms for u in usages if u.p95_latency_ms is not None]
    return Usage(
        turns=sum(u.turns for u in usages),
        elevated=sum(u.elevated for u in usages),
        fallback_or_rejected=sum(u.fallback_or_rejected for u in usages),
        handoffs=sum(u.handoffs for u in usages),
        p95_latency_ms=max(p95s) if p95s else None,
        models=merge_models(u.models for u in usages),
    )


def usage_block(usage: Usage) -> dict[str, Any]:
    return {
        "turnos": usage.turns,
        "turnos_elevados": usage.elevated,
        "taxa_fallback_recusa_pct": pct(usage.fallback_or_rejected, usage.turns),
        "taxa_passagem_corretor_pct": pct(usage.handoffs, usage.turns),
        "p95_latencia_ms": usage.p95_latency_ms,
        "tokens_por_modelo": [
            {"modelo": m.model, "turnos": m.turns, "tokens_entrada": m.tokens_in,
             "tokens_saida": m.tokens_out}
            for m in merge_models([usage.models])
        ],
    }  # fmt: skip


def tenant_block(usage: TenantUsage) -> dict[str, Any]:
    return {
        "real": usage_block(usage.real),
        "test_drive": usage_block(usage.test_drive),
        "alerta_fallback": str(fallback_level(usage.real)),
    }


def global_block(usages: Sequence[TenantUsage]) -> dict[str, Any]:
    """Soma da plataforma; `p95_latencia_ms` aqui é a pior P95 entre as imobiliárias."""
    levels = [fallback_level(u.real) for u in usages]
    return {
        "real": usage_block(merge([u.real for u in usages])),
        "test_drive": usage_block(merge([u.test_drive for u in usages])),
        "alertas_fallback": {str(level): levels.count(level) for level in FallbackLevel},
    }


def windows() -> dict[str, Any]:
    return {
        "janela_dias": METERING_WINDOW_DAYS,
        "fallback_atencao_pct": FALLBACK_WARN_PCT,
        "fallback_critico_pct": FALLBACK_CRIT_PCT,
        "minimo_turnos_reais": MIN_REAL_TURNS,
    }
