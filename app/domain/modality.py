"""Modalidades de negócio: temporada, locação anual e venda (D052). Puro, sem I/O.

Cada imobiliária atende uma ou mais modalidades (`tenant.modalities`); cada imóvel do catálogo
diz em quais modalidades é oferecido (`property.modalities`). Quem resolve a modalidade de uma
conversa é o código (`decision.py`), nunca a IA: a IA só diz o que o cliente pediu.
"""

from __future__ import annotations

import re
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


# --- Modalidade dita pelo cliente (D079) ---------------------------------------------------

_RENT: Final = re.compile(r"\b(?:alu+g\w*|algu(?:el|ar)|locac(?:ao|oes)|locasao|locaca|locar)\b")
"""Aluguel, com os erros de digitação comuns: "alugar", "aluguel", "alugel", "locaçao", "locar"."""
_ANNUAL: Final = re.compile(
    r"\b(?:anual|anualmente|mensal|por mes|ao mes|12 meses|longo prazo|morar|residencial|fixo)\b"
    r"|\b(?:por|ao|de|para) (?:(?:1|um) )?ano\b(?! novo)"
)
"""D113: "por ano", "ao ano", "de 1 ano" também são locação anual ("ano novo" não)."""
_SEASON: Final = re.compile(
    r"\b(?:temporada|diarias?|noites?|feriado|fim de semana|final de semana|reveillon|"
    r"ano novo|natal|carnaval|ferias|pacote)\b|\b\d{1,2}/\d{1,2}\b"
)
_BUY: Final = re.compile(r"\b(?:compr\w*|a venda|financ\w*)\b")


def rental_in_text(
    text: str, enabled: Sequence[Modality], current: Modality | None = None
) -> Modality | None:
    """Aluguel dito pelo cliente → modalidade de aluguel, nunca venda (D079). "Anual", "por mês"
    → locação anual; datas, noites, feriado → temporada. "Alugar" sozinho: a conversa já em
    aluguel continua; senão locação anual (ou temporada, se a imobiliária só tem temporada).
    `None`: o texto não fala em aluguel ou também fala em compra (ambíguo, decide a IA)."""
    folded = _fold(text)
    if not _RENT.search(folded) or _BUY.search(folded):
        return None
    if _ANNUAL.search(folded):
        return Modality.LOCACAO_ANUAL
    if _SEASON.search(folded):
        return Modality.TEMPORADA
    if current in (Modality.TEMPORADA, Modality.LOCACAO_ANUAL):
        return current
    if Modality.LOCACAO_ANUAL in enabled or Modality.TEMPORADA not in enabled:
        return Modality.LOCACAO_ANUAL
    return Modality.TEMPORADA


def stocked(enabled: Sequence[Modality], offered: Iterable[Modality]) -> tuple[Modality, ...]:
    """Modalidades habilitadas que têm imóvel no catálogo (D079): pedir locação anual numa
    imobiliária sem nenhum imóvel de locação diz que não há opções, em vez de cair noutra
    modalidade. Catálogo sem imóvel nenhum: fica o cadastro (o motor já trata a falta de dados)."""
    have = set(offered)
    kept = tuple(m for m in enabled if m in have)
    return kept or tuple(enabled)
