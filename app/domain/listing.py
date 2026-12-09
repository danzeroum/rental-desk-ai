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

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from app.domain.catalog import PropertyData, PropertyType, SortOrder
from app.domain.modality import Modality
from app.domain.places import (
    GENERIC_PLACES,
    in_neighborhood,
    is_generic_place,
    neighborhood_terms,
)
from app.domain.search import MAX_OFFERS, Attribute, attribute_value, unchecked_required

__all__ = ["GENERIC_PLACES", "is_generic_place", "neighborhood_terms"]

MARGIN_PERCENT: Final = 10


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
    parking_min: int | None = None
    suites_min: int | None = None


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
    unchecked: tuple[Attribute, ...] = ()
    """Exigências sem dado no cadastro dos imóveis do pedido (D080): não filtraram."""


def _counts_fit(prop: PropertyData, query: ListingQuery) -> bool:
    """Quartos, vagas e suítes mínimos, contados no cadastro (D052, D080)."""
    return all(
        wanted is None or (have or 0) >= wanted
        for wanted, have in (
            (query.bedrooms_min, prop.bedrooms),
            (query.parking_min, prop.parking_spots),
            (query.suites_min, prop.suites),
        )
    )


def _matches(prop: PropertyData, query: ListingQuery, terms: list[str]) -> bool:
    if not prop.offers(query.modality) or prop.price_for(query.modality) is None:
        return False
    if query.property_type is not None and prop.property_type is not query.property_type:
        return False
    if not _counts_fit(prop, query) or not in_neighborhood(prop, terms):
        return False
    return all(attribute_value(prop, a) is True for a in query.required)


def search_listings(
    query: ListingQuery, properties: Sequence[PropertyData], *, limit: int = MAX_OFFERS
) -> ListingOutcome:
    terms = neighborhood_terms(query.neighborhood, query.generic_places)
    loose = replace(query, required=frozenset())
    unchecked = unchecked_required(
        query.required, [p for p in properties if _matches(p, loose, terms)]
    )
    query = replace(query, required=query.required - unchecked)
    candidates = [
        (prop, prop.price_for(query.modality) or 0)
        for prop in properties
        if _matches(prop, query, terms)
    ]
    if query.budget_max_cents is None:
        rank = _price_rank(query.sort_order) or _bedrooms_then_price(query.bedrooms_min)
        ranked = sorted(candidates, key=_residential_first(query, rank))[:limit]
        offers = tuple(ListingOffer(p, query.modality, price, False) for p, price in ranked)
        outcome = ListingOutcome(query.modality, offers, over_budget=False)
    else:
        outcome = _with_budget(query, candidates, query.budget_max_cents, limit)
    return replace(outcome, unchecked=tuple(sorted(unchecked)))


def _bedroom_gap(prop: PropertyData, wanted: int | None) -> int:
    return (prop.bedrooms or 0) - wanted if wanted is not None else 0


Candidate = tuple[PropertyData, int]
RankKey = Callable[[Candidate], tuple[object, ...]]


def _bedrooms_then_price(wanted: int | None) -> RankKey:
    return lambda c: _no_budget_rank(c, wanted)


def _monthly_total(candidate: Candidate) -> int:
    """Desempate no mesmo preço (D079): aluguel + condomínio + IPTU; encargo sem cadastro conta
    zero (o aluguel já é o mesmo, então só o encargo cadastrado separa os empatados)."""
    prop, price = candidate
    return price + (prop.condo_fee_cents or 0) + (prop.iptu_cents or 0)


_NON_RESIDENTIAL: Final = frozenset({PropertyType.COMERCIAL, PropertyType.TERRENO})


def _residential_first(query: ListingQuery, rank: RankKey) -> RankKey:
    """Sem tipo pedido, casa e apartamento vêm antes de sala comercial e terreno (D080): "o
    mais barato para alugar" não abre com uma sala de R$ 200 para quem procura moradia. Quem
    pede sala ou terreno escolhe o tipo e a regra não se aplica."""
    if query.property_type is not None:
        return rank
    return lambda c: (c[0].property_type in _NON_RESIDENTIAL, *rank(c))


def _price_rank(order: SortOrder | None) -> RankKey | None:
    """Pedido de "mais barato" (menor preço primeiro) ou "mais caro" (maior primeiro)."""
    if order is SortOrder.PRICE_ASC:
        return lambda c: (c[1], _monthly_total(c), c[0].code)
    if order is SortOrder.PRICE_DESC:
        return lambda c: (-c[1], -_monthly_total(c), c[0].code)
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
    order = by_price or rank

    def within_first(item: Candidate) -> tuple[object, ...]:
        # D080: "abaixo de 300 mil" mostra primeiro o que cabe no teto, mesmo com "mais caro"
        # pedido antes; a faixa de +10% vem depois.
        return (item[1] > budget, *order(item))

    fitting = sorted(
        ((p, price) for p, price in candidates if price <= ceiling),
        key=_residential_first(query, within_first),
    )
    if fitting:
        offers = tuple(
            ListingOffer(p, query.modality, price, over_budget=False, within_margin=price > budget)
            for p, price in fitting[:limit]
        )
        return ListingOutcome(query.modality, offers, over_budget=False)
    closest = sorted(candidates, key=_residential_first(query, lambda c: (c[1], c[0].code)))
    closest = closest[:limit]
    offers = tuple(ListingOffer(p, query.modality, price, True) for p, price in closest)
    return ListingOutcome(query.modality, offers, over_budget=bool(offers))
