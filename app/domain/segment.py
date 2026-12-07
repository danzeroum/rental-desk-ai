"""Vocabulário do segmento (D067): a casca do painel é neutra de setor e as palavras do ramo
vêm daqui. Hoje só existe o segmento imobiliária; pousada, restaurante ou clínica entram como
novas linhas, sem mexer nos templates. Puro, sem I/O."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class Rotulos:
    pessoa_equipe: str
    pessoa_equipe_plural: str
    item_catalogo: str
    item_catalogo_plural: str
    cliente: str
    passagem: str


SEGMENTOS: Final = {
    "imobiliaria": Rotulos(
        pessoa_equipe="corretor", pessoa_equipe_plural="corretores",
        item_catalogo="imóvel", item_catalogo_plural="imóveis",
        cliente="cliente", passagem="passagem",
    ),
}  # fmt: skip
"""`cliente` (e não "hóspede"): a casca serve temporada, locação anual e venda."""
PADRAO: Final = "imobiliaria"


def rotulos(segmento: str | None = None) -> Rotulos:
    return SEGMENTOS.get(segmento or PADRAO, SEGMENTOS[PADRAO])
