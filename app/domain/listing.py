"""Busca de imóveis para venda e locação anual (D052). Puro, sem I/O.

Sem datas, hóspedes, tarifas nem bloqueios: o preço é o cadastrado no imóvel (venda: valor
total; locação anual: aluguel por mês), mais condomínio e IPTU quando informados.

Filtros obrigatórios: imóvel oferecido na modalidade, com preço cadastrado; tipo, bairro e
quartos mínimos quando o cliente disse; atributos exigidos = Sim (vazio não conta).
Orçamento: preço ≤ orçamento; se nada passar, os até 3 mais próximos acima, marcados
"acima do orçamento informado" (mesma regra da temporada).
Ordem: quartos mais próximos do pedido (quando pedido); menor preço; código.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from app.domain.catalog import PropertyData, PropertyType
from app.domain.modality import Modality
from app.domain.search import MAX_OFFERS, Attribute, attribute_value

_SPLIT: Final = re.compile(r"\s*(?:,|;|/|\bou\b|\be\b)\s*")


@dataclass(frozen=True)
class ListingQuery:
    modality: Modality
    property_type: PropertyType | None = None
    neighborhood: str | None = None
    bedrooms_min: int | None = None
    required: frozenset[Attribute] = field(default_factory=frozenset)
    budget_max_cents: int | None = None


@dataclass(frozen=True)
class ListingOffer:
    property: PropertyData
    modality: Modality
    price_cents: int
    over_budget: bool


def monthly_total_cents(offer: ListingOffer) -> int | None:
    """Locação anual: aluguel + condomínio + IPTU por mês (só com os dois encargos)."""
    prop = offer.property
    if offer.modality is not Modality.LOCACAO_ANUAL:
        return None
    if prop.condo_fee_cents is None or prop.iptu_cents is None:
        return None
    return offer.price_cents + prop.condo_fee_cents + prop.iptu_cents


@dataclass(frozen=True)
class ListingOutcome:
    modality: Modality
    offers: tuple[ListingOffer, ...]
    over_budget: bool


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def neighborhood_terms(text: str | None) -> list[str]:
    """ "Maitinga, Indaiá ou Riviera" → ["maitinga", "indaia", "riviera"]."""
    if not text:
        return []
    return [t for t in (_fold(p) for p in _SPLIT.split(_fold(text))) if len(t) >= 2]  # noqa: PLR2004


def _in_neighborhood(prop: PropertyData, terms: list[str]) -> bool:
    if not terms:
        return True
    where = _fold(prop.neighborhood or "")
    return bool(where) and any(term in where for term in terms)


def _matches(prop: PropertyData, query: ListingQuery, terms: list[str]) -> bool:
    if not prop.offers(query.modality) or prop.price_for(query.modality) is None:
        return False
    if query.property_type is not None and prop.property_type is not query.property_type:
        return False
    if query.bedrooms_min is not None and (prop.bedrooms or 0) < query.bedrooms_min:
        return False
    if not _in_neighborhood(prop, terms):
        return False
    return all(attribute_value(prop, a) is True for a in query.required)


def search_listings(
    query: ListingQuery, properties: Sequence[PropertyData], *, limit: int = MAX_OFFERS
) -> ListingOutcome:
    terms = neighborhood_terms(query.neighborhood)
    candidates = [
        (prop, prop.price_for(query.modality) or 0)
        for prop in properties
        if _matches(prop, query, terms)
    ]
    over_budget = False
    if query.budget_max_cents is not None:
        within = [(p, price) for p, price in candidates if price <= query.budget_max_cents]
        if within or not candidates:
            candidates = within
        else:
            over_budget = True
            candidates = sorted(candidates, key=lambda c: (c[1], c[0].code))[:limit]
    wanted = query.bedrooms_min

    def rank(item: tuple[PropertyData, int]) -> tuple[int, int, str]:
        prop, price = item
        extra = (prop.bedrooms or 0) - wanted if wanted is not None else 0
        return extra, price, prop.code

    ranked = sorted(candidates, key=rank)[:limit]
    offers = tuple(ListingOffer(p, query.modality, price, over_budget) for p, price in ranked)
    return ListingOutcome(query.modality, offers, over_budget)
