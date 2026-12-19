"""Atividade do Atendimento (D127): horário comercial fixo e indicadores do livro de decisões.

Puro, sem I/O. Recebe as linhas já lidas de `decision_ledger` (só categorias e códigos de
imóvel do catálogo, nada de pessoa) e devolve contagens prontas para o painel.

Regra de horário comercial, no fuso America/Sao_Paulo, igual para todas as imobiliárias:
segunda a sexta 09:00 ≤ hora < 18:00; sábado 09:00 ≤ hora < 13:00; domingo e os feriados
nacionais de data fixa (`HOLIDAYS`) ficam fora. Não é o horário configurado pela imobiliária
(esse vale para o plantão e o relatório de Resultados): é uma régua única para responder
"quanto do atendimento caiu fora do expediente típico".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time
from typing import Final

from app.core.config import TIMEZONE
from app.domain.decision_ledger import ValidatorOutcome

HOLIDAYS: Final[frozenset[tuple[int, int]]] = frozenset(
    {(1, 1), (21, 4), (1, 5), (7, 9), (12, 10), (2, 11), (15, 11), (20, 11), (25, 12)}
)
"""Feriados nacionais de data fixa, como (dia, mês). Os móveis (Carnaval, Sexta-feira Santa,
Corpus Christi) e os estaduais/municipais não entram: a régua é simples e igual para todos."""

OPEN: Final = time(9, 0)
CLOSE_WEEKDAY: Final = time(18, 0)
CLOSE_SATURDAY: Final = time(13, 0)
SATURDAY: Final = 5
"""`datetime.weekday()`: 0 = segunda … 5 = sábado, 6 = domingo."""
PERIOD_DAYS: Final = (7, 30)
DEFAULT_DAYS: Final = 30
TOP_CODES: Final = 5
GUARD_OUTCOMES: Final = frozenset({ValidatorOutcome.REJECTED, ValidatorOutcome.FALLBACK})
"""Travas de proteção acionadas: o validador recusou ao menos uma tentativa ou saíram as
frases fixas. Bloqueios de endereço (D101) não têm marca própria no livro e não entram."""


def is_business_hours(moment: datetime) -> bool:
    """`moment` com fuso (UTC no banco) → dentro do horário comercial em America/Sao_Paulo?"""
    if moment.tzinfo is None:
        raise ValueError("moment precisa de fuso horário")
    local = moment.astimezone(TIMEZONE)
    if (local.day, local.month) in HOLIDAYS:
        return False
    weekday, clock = local.weekday(), local.time()
    if weekday < SATURDAY:
        return OPEN <= clock < CLOSE_WEEKDAY
    if weekday == SATURDAY:
        return OPEN <= clock < CLOSE_SATURDAY
    return False


def period_days(value: str | None) -> int:
    """`?dias=` do painel: 7 ou 30; qualquer outra coisa volta ao padrão (30)."""
    return int(value) if value in {str(d) for d in PERIOD_DAYS} else DEFAULT_DAYS


def percent(part: int, total: int) -> int:
    """Porcentagem inteira, arredondada para cima a partir de ,5 (sem o arredondamento
    bancário do `round`). Total zero → 0."""
    return (200 * part + total) // (2 * total) if total else 0


@dataclass(frozen=True, slots=True)
class LedgerTurn:
    """O mínimo de uma linha do livro para os indicadores (nenhum texto, nenhuma pessoa)."""

    created_at: datetime
    validator_outcome: str
    handoff_reason: str | None
    property_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Share:
    part: int
    total: int

    @property
    def pct(self) -> int:
        return percent(self.part, self.total)


@dataclass(frozen=True, slots=True)
class ActivitySummary:
    turns: int
    out_of_hours: Share
    handoffs: Share
    top_codes: tuple[tuple[str, int], ...]
    guards: int

    @property
    def empty(self) -> bool:
        return self.turns == 0


def summarize(turns: Iterable[LedgerTurn]) -> ActivitySummary:
    """Agrega os turnos reais (o chamador já tirou os de test-drive).

    Um código de imóvel conta uma vez por turno, mesmo se repetido na lista. Empate no top 5
    desempata pelo código, para a página não mudar de ordem entre recargas.
    """
    total = outside = handoffs = guards = 0
    codes: Counter[str] = Counter()
    for turn in turns:
        total += 1
        outside += not is_business_hours(turn.created_at)
        handoffs += turn.handoff_reason is not None
        guards += turn.validator_outcome in GUARD_OUTCOMES
        codes.update(set(turn.property_codes))
    top = sorted(codes.items(), key=lambda item: (-item[1], item[0]))[:TOP_CODES]
    return ActivitySummary(
        turns=total,
        out_of_hours=Share(outside, total),
        handoffs=Share(handoffs, total),
        top_codes=tuple(top),
        guards=guards,
    )
