"""Catálogo no app móvel (D098), sem I/O: rótulo de preço, destaques e filtro da busca.

Valores vêm só do cadastro aprovado (planilha) e das tarifas; o app nunca calcula preço.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.catalog import TYPE_LABELS, PropertyData
from app.domain.modality import Modality
from app.domain.render import SEASON_PRICE_LINE, brl, fold_text


@dataclass(frozen=True)
class CatalogFilter:
    text: str = ""
    neighborhood: str | None = None
    min_bedrooms: int | None = None
    max_price_cents: int | None = None


def shown_prices(
    prop: PropertyData, enabled: Sequence[Modality], daily_from: int | None
) -> list[tuple[int | None, str]]:
    """(valor comparável, rótulo) de cada modalidade atendida, na ordem da imobiliária."""
    prices: list[tuple[int | None, str]] = []
    for modality in enabled:
        if not prop.offers(modality):
            continue
        if modality is Modality.TEMPORADA:
            label = f"Diárias a partir de {brl(daily_from)}" if daily_from else SEASON_PRICE_LINE
            prices.append((daily_from, label))
        elif modality is Modality.LOCACAO_ANUAL and prop.monthly_rent_cents is not None:
            prices.append((prop.monthly_rent_cents, f"Aluguel: {brl(prop.monthly_rent_cents)}/mês"))
        elif modality is Modality.VENDA and prop.sale_price_cents is not None:
            prices.append((prop.sale_price_cents, f"Venda: {brl(prop.sale_price_cents)}"))
    return prices


def price_label(
    prop: PropertyData, enabled: Sequence[Modality], daily_from: int | None
) -> str | None:
    prices = shown_prices(prop, enabled, daily_from)
    return " · ".join(label for _, label in prices) or None


def highlights(prop: PropertyData) -> list[str]:
    items = []
    if prop.has_pool:
        items.append("Piscina")
    if prop.accepts_pets:
        items.append("Aceita pet")
    if prop.has_wifi:
        items.append("Wi-Fi")
    if prop.has_barbecue:
        items.append("Churrasqueira")
    if prop.ac_in_bedrooms:
        items.append("Ar nos quartos")
    if prop.beach_distance_m is not None:
        items.append(f"{prop.beach_distance_m}m da praia")
    return items


def type_label(prop: PropertyData) -> str | None:
    return TYPE_LABELS[prop.property_type] if prop.property_type else None


def matches(
    prop: PropertyData, query: CatalogFilter, enabled: Sequence[Modality], daily_from: int | None
) -> bool:
    """Busca sem acento por código, título e bairro; filtros só com o dado preenchido."""
    text = fold_text(query.text.strip())
    haystack = fold_text(f"{prop.code} {prop.title} {prop.neighborhood or ''}")
    if text and text not in haystack:
        return False
    if query.neighborhood and prop.neighborhood != query.neighborhood:
        return False
    if query.min_bedrooms is not None and (prop.bedrooms or 0) < query.min_bedrooms:
        return False
    if query.max_price_cents is not None:
        values = [v for v, _ in shown_prices(prop, enabled, daily_from) if v is not None]
        if not values or min(values) > query.max_price_cents:
            return False
    return True
