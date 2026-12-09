"""Busca e ranking de casas (SPEC, seção 6). Puro, sem I/O.

Filtros obrigatórios: capacidade ≥ hóspedes; atributos exigidos = Sim (vazio não
conta); sem bloqueio sobreposto (só com dados frescos); cotável.
Orçamento: total ≤ orçamento; se nada passar, as até 3 mais próximas acima,
marcadas "acima do orçamento informado".
Ordem: sem flags antes de com flags; menor folga de capacidade; menor total; código.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from app.domain.catalog import BlockData, PropertyData, PropertyType, RateData, SortOrder
from app.domain.modality import Modality
from app.domain.places import in_neighborhood
from app.domain.pricing import Quote, Stay, quote

MAX_OFFERS: Final = 3
FRESHNESS_LIMIT: Final = timedelta(hours=24)


class Attribute(StrEnum):
    """Atributos que o hóspede pode exigir (nomes do esquema de extração do SPEC)."""

    PISCINA = "piscina"
    PET = "pet"
    AR_QUARTOS = "ar_quartos"
    WIFI = "wifi"
    CHURRASQUEIRA = "churrasqueira"
    FESTA = "festa"
    MOBILIADO = "mobiliado"
    GARAGEM = "garagem"


ATTRIBUTE_FIELDS: Final[dict[Attribute, str]] = {
    Attribute.PISCINA: "has_pool",
    Attribute.PET: "accepts_pets",
    Attribute.AR_QUARTOS: "ac_in_bedrooms",
    Attribute.WIFI: "has_wifi",
    Attribute.CHURRASQUEIRA: "has_barbecue",
    Attribute.FESTA: "allows_parties",
    Attribute.MOBILIADO: "furnished",
}


def attribute_value(prop: PropertyData, attribute: Attribute) -> bool | None:
    """Sim/Não/desconhecido; garagem vem do número de vagas (0 = não, vazio = não sabemos)."""
    if attribute is Attribute.GARAGEM:
        return None if prop.parking_spots is None else prop.parking_spots > 0
    value: bool | None = getattr(prop, ATTRIBUTE_FIELDS[attribute])
    return value


@dataclass(frozen=True)
class SearchQuery:
    stay: Stay
    guests: int
    required: frozenset[Attribute] = field(default_factory=frozenset)
    budget_max_cents: int | None = None
    sort_order: SortOrder | None = None
    """"Mais barato/mais caro": ordena só pelo total da estadia (D055)."""
    neighborhoods: tuple[str, ...] = ()
    """Bairros pedidos, já normalizados (`places.neighborhood_terms`); vazio = todos (D079)."""
    property_type: PropertyType | None = None
    """Tipo pedido ("casa"): filtra também na temporada (D080)."""


@dataclass(frozen=True)
class Offer:
    property: PropertyData
    quote: Quote
    over_budget: bool
    availability_confirmed: bool
    """Falso com dados vencidos (RF13): o card diz "disponibilidade a confirmar"."""


@dataclass(frozen=True)
class SearchOutcome:
    offers: tuple[Offer, ...]
    data_stale: bool
    over_budget: bool
    unchecked: tuple[Attribute, ...] = ()
    """Exigências sem dado em nenhum imóvel do pedido: não filtraram (D080), a resposta avisa."""


def is_data_stale(updated_at: datetime | None, now: datetime) -> bool:
    """Datas vencidas: nunca atualizadas ou atualizadas há mais de 24 h (RF13)."""
    return updated_at is None or now - updated_at > FRESHNESS_LIMIT


def _matches(prop: PropertyData, query: SearchQuery) -> bool:
    if not prop.offers(Modality.TEMPORADA):
        return False
    if prop.max_guests is None or prop.max_guests < query.guests:
        return False
    if not in_neighborhood(prop, list(query.neighborhoods)):
        return False
    if query.property_type is not None and prop.property_type not in (None, query.property_type):
        # D080: tipo diferente do pedido sai; sem tipo no cadastro (temporada antiga) fica.
        return False
    return all(attribute_value(prop, a) is True for a in query.required)


def unchecked_required(
    required: frozenset[Attribute], candidates: Sequence[PropertyData]
) -> frozenset[Attribute]:
    """Exigências que nenhum candidato tem preenchidas (sim ou não) no cadastro (D080): filtrar
    por elas zeraria a busca por falta de dado, não por falta de imóvel. Saem do filtro e a
    resposta diz que não consta na ficha."""
    return frozenset(a for a in required if all(attribute_value(p, a) is None for p in candidates))


def _is_blocked(code: str, stay: Stay, blocks: Sequence[BlockData]) -> bool:
    return any(
        b.property_code == code and b.overlaps(stay.check_in, stay.check_out) for b in blocks
    )


def _rank_key(prop: PropertyData, q: Quote, guests: int) -> tuple[bool, int, int, str]:
    return (bool(q.flags), (prop.max_guests or guests) - guests, q.total_cents, prop.code)


def _sort_key(prop: PropertyData, q: Quote, query: SearchQuery) -> tuple[object, ...]:
    if query.sort_order is SortOrder.PRICE_ASC:
        return (q.total_cents, prop.code)
    if query.sort_order is SortOrder.PRICE_DESC:
        return (-q.total_cents, prop.code)
    return _rank_key(prop, q, query.guests)


def search(
    query: SearchQuery,
    properties: Sequence[PropertyData],
    rates: Sequence[RateData],
    blocks: Sequence[BlockData],
    *,
    data_fresh: bool,
    limit: int = MAX_OFFERS,
) -> SearchOutcome:
    rates_by_code: dict[str, list[RateData]] = defaultdict(list)
    for rate in rates:
        rates_by_code[rate.property_code].append(rate)

    loose = replace(query, required=frozenset())
    unchecked = unchecked_required(query.required, [p for p in properties if _matches(p, loose)])
    query = replace(query, required=query.required - unchecked)
    candidates: list[tuple[PropertyData, Quote]] = []
    for prop in properties:
        if not _matches(prop, query):
            continue
        if data_fresh and _is_blocked(prop.code, query.stay, blocks):
            continue
        q = quote(query.stay, rates_by_code.get(prop.code, []))
        if q is not None:
            candidates.append((prop, q))

    over_budget = False
    if query.budget_max_cents is not None:
        within = [(p, q) for p, q in candidates if q.total_cents <= query.budget_max_cents]
        if within or not candidates:
            candidates = within
        else:
            over_budget = True
            candidates = sorted(candidates, key=lambda c: (c[1].total_cents, c[0].code))[:limit]

    ranked = sorted(candidates, key=lambda c: _sort_key(c[0], c[1], query))[:limit]
    offers = tuple(
        Offer(prop, q, over_budget=over_budget, availability_confirmed=data_fresh)
        for prop, q in ranked
    )
    return SearchOutcome(
        offers=offers, data_stale=not data_fresh, over_budget=over_budget,
        unchecked=tuple(sorted(unchecked)),
    )  # fmt: skip
