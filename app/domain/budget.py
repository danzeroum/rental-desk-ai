"""Escala do valor dito pelo cliente (D080). Puro, sem I/O.

A IA extrai o número ("até 450" → 450); quem decide a grandeza é o código, olhando a modalidade
e o turno anterior:

- "mil", "k" sozinhos completam o valor do turno anterior ("até 450" + "mil, tá?" = 450 mil);
- valor de compra (R$ 50 mil ou mais) com a modalidade só presumida vira compra: ninguém paga
  R$ 500 mil de aluguel por mês;
- valor pequeno numa compra é em milhares ("apartamento à venda até 450" = 450 mil);
- valor pequeno sem modalidade numa imobiliária de compra e locação é ambíguo: pergunta antes
  de filtrar errado;
- "tá apertado", "achei caro" sem pedido de desconto é orçamento curto, não negociação: pergunta
  o teto em vez de passar ao corretor.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from app.domain.modality import Modality

THOUSANDS_BELOW: Final = 10_000
"""Valor anterior abaixo disso pode ser completado por "mil"."""
SALE_FLOOR_BRL: Final = 50_000
"""A partir disso o valor é de compra, nunca de aluguel mensal."""
SMALL_BRL: Final = 1_000
"""Abaixo disso, numa compra, o cliente falou em milhares."""

NEGOTIATION_CUES: Final = (
    "desconto", "mais barato", "abaix", "menos", "negoci", "faz por", "fazer por", "promoc",
    "melhor preco", "melhor valor", "contraproposta", "proposta", "dou ", "fecho por",
    "fecha por", "fechar por", "fecharia por", "deixa por", "faria por",  # D115
)  # fmt: skip
"""Pedido de condição: vai ao corretor (Lei 6.530; D078)."""
_CONCERN_CUES: Final = (
    "caro", "cara ", "caras", "apertad", "puxad", "salgad", "orcamento", "nao cabe", "bolso",
    "fora da minha realidade", "muito alto", "muito alta",
)  # fmt: skip
_FRAGMENT: Final = re.compile(r"^\W*(?:mil|k)\b")


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def asks_condition(text: str) -> bool:
    """Pedido explícito de desconto ou de condição (negociação de verdade)."""
    folded = f"{fold(text)} "
    return any(cue in folded for cue in NEGOTIATION_CUES)


def price_concern(text: str) -> bool:
    """ "Achei caro", "tá apertado": orçamento curto, sem pedido de desconto."""
    folded = f"{fold(text)} "
    return any(cue in folded for cue in _CONCERN_CUES) and not asks_condition(text)


def completes_thousands(text: str, previous_brl: int | None) -> int | None:
    """ "mil, tá?" depois de "até 450": o teto anterior em milhares; `None` se não for isso."""
    if previous_brl is None or previous_brl >= THOUSANDS_BELOW:
        return None
    folded = fold(text)
    if any(ch.isdigit() for ch in folded) or not _FRAGMENT.search(folded):
        return None
    return previous_brl * 1000


@dataclass(frozen=True)
class Scale:
    budget_brl: int | None
    modality: Modality | None
    ambiguous: bool = False


def scale(
    budget_brl: int | None,
    *,
    modality: Modality | None,
    presumed: bool,
    enabled: Sequence[Modality],
    rental_said: bool,
) -> Scale:
    """Grandeza do teto e a modalidade que ela revela. `presumed`: a modalidade atual não foi
    dita pelo cliente (busca parcial ou nenhuma). `rental_said`: o texto fala em aluguel."""
    if budget_brl is None or modality is Modality.TEMPORADA:
        return Scale(budget_brl, None)
    free = modality is None or presumed
    sale_value = budget_brl >= SALE_FLOOR_BRL and Modality.VENDA in enabled and not rental_said
    if sale_value and (free or modality is Modality.LOCACAO_ANUAL):
        return Scale(budget_brl, Modality.VENDA)
    if budget_brl < SMALL_BRL and modality is Modality.VENDA and not presumed:
        return Scale(budget_brl * 1000, None)
    both = Modality.VENDA in enabled and Modality.LOCACAO_ANUAL in enabled
    if budget_brl < SMALL_BRL and free and both and not rental_said:
        return Scale(budget_brl, None, ambiguous=True)
    return Scale(budget_brl, None)


def split_thousands(text: str, budget_brl: int | None) -> int | None:
    """ "até 450" e "mil" no mesmo lote (mensagens picadas que o debounce juntou): o número
    seguido de "mil"/"k" na linha ou mensagem seguinte é em milhares. `None` se não for o caso."""
    if budget_brl is None or budget_brl >= THOUSANDS_BELOW:
        return None
    pattern = rf"(?<![\d.,]){budget_brl}\s*[\n,.;!?-]+\s*(?:mil|k)\b"
    return budget_brl * 1000 if re.search(pattern, fold_lines(text)) else None


def fold_lines(text: str) -> str:
    """Como `fold`, mas mantendo as quebras de linha (cada mensagem do lote numa linha)."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))
