"""Bairros pedidos pelo cliente comparados ao bairro do cadastro (D054, D079). Puro, sem I/O.

Vale para as três modalidades: "Riviera" casa com "Riviera de São Lourenço"; município e região
("Bertioga", "litoral", as cidades do perfil) não filtram; "região central" é o Centro.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from app.domain.catalog import PropertyData

_SPLIT: Final = re.compile(r"\s*(?:,|;|/|\bou\b|\be\b|\bem\b)\s*")
_SYNONYMS: Final = {
    "regiao central": "centro", "area central": "centro", "centro da cidade": "centro",
    "parte central": "centro", "central": "centro",
}  # fmt: skip
"""Como o cliente chama o bairro e como ele aparece no cadastro (D079)."""


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


GENERIC_PLACES: Final = frozenset({
    "bertioga", "litoral", "litoral norte", "litoral sul", "litoral paulista", "praia",
    "sao paulo", "sp", "estado de sao paulo", "regiao", "cidade", "qualquer bairro",
    "qualquer lugar", "todos os bairros",
})  # fmt: skip
"""Município, região ou "qualquer": não é bairro, então não filtra (D054). O catálogo guarda o
bairro (Maitinga, Indaiá...); filtrar por "Bertioga" não acharia nada."""
_PLACE_PREFIX: Final = re.compile(r"^(?:bairro|municipio de|cidade de|regiao de|praia de|em)\s+")
_STATE_SUFFIX: Final = re.compile(r"\s*-\s*[a-z]{2}$")
""""Bertioga - SP" → "bertioga"."""


def _term(part: str) -> str:
    term = _STATE_SUFFIX.sub("", _PLACE_PREFIX.sub("", _fold(part)).strip()).strip()
    return _SYNONYMS.get(term, term)


def neighborhood_terms(text: str | None, generic: frozenset[str] = frozenset()) -> list[str]:
    """Ex.: "Maitinga, Indaiá ou Riviera" → ["maitinga", "indaia", "riviera"]. Município e
    região ("Bertioga", "litoral", as cidades do perfil da imobiliária) saem: buscar em Bertioga
    é buscar em todos os bairros."""
    if not text:
        return []
    terms = (_term(p) for p in _SPLIT.split(_fold(text)))
    skip = GENERIC_PLACES | generic
    return [t for t in terms if len(t) >= 2 and t not in skip]  # noqa: PLR2004


def is_generic_place(text: str | None, generic: frozenset[str] = frozenset()) -> bool:
    """Informou lugar, mas nenhum bairro (ex.: só "Bertioga")."""
    return bool(text and text.strip()) and not neighborhood_terms(text, generic)


def in_neighborhood(prop: PropertyData, terms: list[str]) -> bool:
    if not terms:
        return True
    """Palavra inteira: "Riviera" casa com "Riviera de São Lourenço", mas "Módulo 1" não casa
    com "Módulo 10" (D079)."""
    where = _fold(prop.neighborhood or "")
    return bool(where) and any(re.search(rf"\b{re.escape(t)}\b", where) for t in terms)


_CENTRAL: Final = re.compile(r"\b(?:regiao central|area central|centro da cidade|parte central)\b")


def central_in_text(text: str) -> bool:
    """O cliente pediu o Centro com outras palavras ("na região central")."""
    return _CENTRAL.search(_fold(text)) is not None


def catalog_name(terms: list[str], properties: list[PropertyData]) -> str | None:
    """Nome do bairro como está no cadastro ("indaia" → "Indaiá"), para a resposta."""
    for prop in properties:
        if prop.neighborhood and in_neighborhood(prop, terms):
            return prop.neighborhood
    return None
