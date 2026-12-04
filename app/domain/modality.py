"""Modalidades de negócio: temporada, locação anual e venda (D052). Puro, sem I/O.

Cada imobiliária atende uma ou mais modalidades (`tenant.modalities`); cada imóvel do catálogo
diz em quais modalidades é oferecido (`property.modalities`). Quem resolve a modalidade de uma
conversa é o código (`decision.py`), nunca a IA: a IA só diz o que o cliente pediu.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from enum import StrEnum
from typing import Final


class Modality(StrEnum):
    TEMPORADA = "temporada"
    LOCACAO_ANUAL = "locacao_anual"
    VENDA = "venda"


UNDEFINED: Final = "indefinido"
"""Valor da extração quando o cliente não disse a modalidade (vira `None` no estado)."""
DEFAULT_MODALITIES: Final = (Modality.TEMPORADA,)
"""Imobiliárias e imóveis de antes das modalidades: só temporada (comportamento original)."""
ORDER: Final = (Modality.TEMPORADA, Modality.LOCACAO_ANUAL, Modality.VENDA)
LABELS: Final = {
    Modality.TEMPORADA: "Temporada",
    Modality.LOCACAO_ANUAL: "Locação anual",
    Modality.VENDA: "Venda",
}
CLIENT_WORDS: Final = {
    Modality.TEMPORADA: "temporada (aluguel por dias)",
    Modality.LOCACAO_ANUAL: "locação anual",
    Modality.VENDA: "compra",
}
"""Como a modalidade aparece na pergunta ao cliente."""
LISTING_MODALITIES: Final = frozenset({Modality.LOCACAO_ANUAL, Modality.VENDA})
"""Modalidades sem datas nem hóspedes: o preço vem direto do cadastro do imóvel."""

_ALIASES: Final = {
    "temporada": Modality.TEMPORADA,
    "aluguel por temporada": Modality.TEMPORADA,
    "locacao por temporada": Modality.TEMPORADA,
    "locacao_anual": Modality.LOCACAO_ANUAL,
    "locacao anual": Modality.LOCACAO_ANUAL,
    "aluguel anual": Modality.LOCACAO_ANUAL,
    "anual": Modality.LOCACAO_ANUAL,
    "venda": Modality.VENDA,
    "compra": Modality.VENDA,
}


class InvalidModalityError(ValueError):
    pass


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower().replace("_", " "))
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(folded.split())


def parse_modality(text: str) -> Modality:
    """Nome escrito por gente ("Locação anual", "venda") → modalidade; erro se desconhecido."""
    found = _ALIASES.get(_fold(text)) or _ALIASES.get(_fold(text).replace(" ", "_"))
    if found is None:
        raise InvalidModalityError(f"modalidade desconhecida: {text.strip()!r}")
    return found


def normalize(values: Iterable[str]) -> tuple[Modality, ...]:
    """Lista guardada (banco, formulário) → modalidades válidas, sem repetição, na ordem
    canônica; vazia ou só com valores desconhecidos → só temporada (retrocompatível)."""
    chosen = set()
    for value in values:
        try:
            chosen.add(parse_modality(str(value)))
        except InvalidModalityError:
            continue
    return tuple(m for m in ORDER if m in chosen) or DEFAULT_MODALITIES


def parse_list(text: str) -> tuple[Modality, ...]:
    """Célula da planilha: "venda, locação anual" (vírgula, ponto e vírgula, barra ou "e")."""
    parts = [p for p in _fold(text).replace(";", ",").replace("/", ",").replace(" e ", ",")
             .split(",") if p.strip()]  # fmt: skip
    found = {parse_modality(p) for p in parts}
    return tuple(m for m in ORDER if m in found)


def join_options(items: Sequence[str], conjunction: str = "ou") -> str:
    """["a"] → "a"; ["a", "b", "c"] → "a, b ou c"."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {conjunction} {items[-1]}"


def labels(modalities: Iterable[Modality]) -> list[str]:
    return [LABELS[m] for m in modalities]
