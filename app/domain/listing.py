"""Busca de imóveis para venda e locação anual (D052). Puro, sem I/O.

Sem datas, hóspedes, tarifas nem bloqueios: o preço é o cadastrado no imóvel (venda: valor
total; locação anual: aluguel por mês), mais condomínio e IPTU quando informados.

Filtros obrigatórios: imóvel oferecido na modalidade, com preço cadastrado; tipo, bairro e
quartos mínimos quando o cliente disse; atributos exigidos = Sim (vazio não conta).
Com valor informado (D053): entram os imóveis até o valor e os até 10% acima. Ordem: primeiro os
dentro do teto, do mais próximo ao valor para baixo; depois os da tolerância, do menor excesso ao
maior; desempate por quartos mais próximos do pedido e código. Nada nem com +10%: os até 3 mais
baratos acima, marcados "acima do valor informado".
Sem valor: quartos mais próximos do pedido (quando pedido); menor preço; código.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Final

from app.domain.catalog import PropertyData, PropertyType, SortOrder
from app.domain.modality import Modality
from app.domain.search import MAX_OFFERS, Attribute, attribute_value

MARGIN_PERCENT: Final = 10
_SPLIT: Final = re.compile(r"\s*(?:,|;|/|\bou\b|\be\b|\bem\b)\s*")


@dataclass(frozen=True)
class ListingQuery:
    modality: Modality
    property_type: PropertyType | None = None
    neighborhood: str | None = None
    bedrooms_min: int | None = None
    required: frozenset[Attribute] = field(default_factory=frozenset)
    budget_max_cents: int | None = None
    sort_order: SortOrder | None = None
    """"Mais barato/mais caro": só o preço ordena (o teto do valor, se houver, continua)."""
    generic_places: frozenset[str] = frozenset()
    """Cidades da própria imobiliária (perfil institucional, D059): não são bairro."""


@dataclass(frozen=True)
class ListingOffer:
    property: PropertyData
    modality: Modality
    price_cents: int
    over_budget: bool
    within_margin: bool = False
    """Acima do valor informado, mas dentro da tolerância de 10% (aviso discreto no cartão)."""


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
    return _STATE_SUFFIX.sub("", _PLACE_PREFIX.sub("", _fold(part)).strip()).strip()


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
    terms = neighborhood_terms(query.neighborhood, query.generic_places)
    candidates = [
        (prop, prop.price_for(query.modality) or 0)
        for prop in properties
        if _matches(prop, query, terms)
    ]
    if query.budget_max_cents is None:
        rank = _price_rank(query.sort_order) or _bedrooms_then_price(query.bedrooms_min)
        ranked = sorted(candidates, key=rank)[:limit]
        offers = tuple(ListingOffer(p, query.modality, price, False) for p, price in ranked)
        return ListingOutcome(query.modality, offers, over_budget=False)
    return _with_budget(query, candidates, query.budget_max_cents, limit)


def _bedroom_gap(prop: PropertyData, wanted: int | None) -> int:
    return (prop.bedrooms or 0) - wanted if wanted is not None else 0


Candidate = tuple[PropertyData, int]
RankKey = Callable[[Candidate], tuple[object, ...]]


def _bedrooms_then_price(wanted: int | None) -> RankKey:
    return lambda c: _no_budget_rank(c, wanted)


def _price_rank(order: SortOrder | None) -> RankKey | None:
    """Pedido de "mais barato" (menor preço primeiro) ou "mais caro" (maior primeiro)."""
    if order is SortOrder.PRICE_ASC:
        return lambda c: (c[1], c[0].code)
    if order is SortOrder.PRICE_DESC:
        return lambda c: (-c[1], c[0].code)
    return None


def _no_budget_rank(item: tuple[PropertyData, int], wanted: int | None) -> tuple[int, int, str]:
    """Sem valor informado: quartos mais próximos do pedido, menor preço, código."""
    prop, price = item
    return _bedroom_gap(prop, wanted), price, prop.code


def margin_ceiling(budget_cents: int) -> int:
    """Teto com a tolerância: até 10% acima do valor informado (D053)."""
    return budget_cents + budget_cents * MARGIN_PERCENT // 100


def _with_budget(
    query: ListingQuery, candidates: list[tuple[PropertyData, int]], budget: int, limit: int
) -> ListingOutcome:
    """Dentro do teto, do mais próximo ao valor para baixo; depois a faixa de até +10%, do menor
    excesso ao maior. Nada nem com +10%: os mais baratos acima, marcados (regra da temporada)."""
    wanted = query.bedrooms_min
    ceiling = margin_ceiling(budget)

    def rank(item: tuple[PropertyData, int]) -> tuple[int, int, int, str]:
        prop, price = item
        return (price > budget, abs(budget - price), _bedroom_gap(prop, wanted), prop.code)

    by_price = _price_rank(query.sort_order)
    fitting = sorted(
        ((p, price) for p, price in candidates if price <= ceiling), key=by_price or rank
    )
    if fitting:
        offers = tuple(
            ListingOffer(p, query.modality, price, over_budget=False, within_margin=price > budget)
            for p, price in fitting[:limit]
        )
        return ListingOutcome(query.modality, offers, over_budget=False)
    closest = sorted(candidates, key=lambda c: (c[1], c[0].code))[:limit]
    offers = tuple(ListingOffer(p, query.modality, price, True) for p, price in closest)
    return ListingOutcome(query.modality, offers, over_budget=bool(offers))
