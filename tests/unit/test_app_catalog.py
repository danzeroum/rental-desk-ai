"""Catálogo do app (D098): preço do cadastro, destaques e busca sem acento."""

from __future__ import annotations

from app.domain.app_catalog import (
    CatalogFilter,
    highlights,
    matches,
    price_label,
    shown_prices,
    type_label,
)
from app.domain.catalog import PropertyData, PropertyType
from app.domain.modality import Modality

ALL = (Modality.TEMPORADA, Modality.LOCACAO_ANUAL, Modality.VENDA)


def _prop(**overrides: object) -> PropertyData:
    values: dict[str, object] = {
        "code": "CASA01", "title": "Casa da Praia", "neighborhood": "Itaguá", "bedrooms": 3,
        "max_guests": 8, "has_pool": True, "accepts_pets": False, "beach_distance_m": 200,
        "photos_url": None, "suites": None, "bathrooms": None, "parking_spots": None,
        "allows_parties": None, "ac_in_bedrooms": None, "has_wifi": None, "has_barbecue": None,
        "public_notes": None,
    }  # fmt: skip
    values.update(overrides)
    return PropertyData(**values)  # type: ignore[arg-type]


def test_season_price_comes_from_the_rates_or_says_it_depends() -> None:
    assert price_label(_prop(), ALL, 45_000) == "Diárias a partir de R$ 450,00"
    assert price_label(_prop(), ALL, None) is not None
    assert "corretor" in (price_label(_prop(), ALL, None) or "")


def test_annual_and_sale_prices_come_from_the_registry() -> None:
    prop = _prop(
        modalities=(Modality.LOCACAO_ANUAL, Modality.VENDA),
        monthly_rent_cents=350_000, sale_price_cents=90_000_000,
    )  # fmt: skip
    assert shown_prices(prop, ALL, None) == [
        (350_000, "Aluguel: R$ 3.500,00/mês"), (90_000_000, "Venda: R$ 900.000,00"),
    ]  # fmt: skip
    only_sale = shown_prices(prop, (Modality.VENDA,), None)
    assert only_sale == [(90_000_000, "Venda: R$ 900.000,00")]


def test_highlights_only_from_filled_fields() -> None:
    assert highlights(_prop()) == ["Piscina", "200m da praia"]
    assert highlights(_prop(has_pool=None, beach_distance_m=None)) == []
    assert type_label(_prop(property_type=PropertyType.CASA)) == "Casa"
    assert type_label(_prop()) is None


def test_search_ignores_accents_and_case() -> None:
    assert matches(_prop(), CatalogFilter(text="itagua"), ALL, 45_000)
    assert matches(_prop(), CatalogFilter(text="casa01"), ALL, 45_000)
    assert not matches(_prop(), CatalogFilter(text="centro"), ALL, 45_000)


def test_filters_by_neighborhood_bedrooms_and_price() -> None:
    prop = _prop()
    assert matches(prop, CatalogFilter(neighborhood="Itaguá"), ALL, 45_000)
    assert not matches(prop, CatalogFilter(neighborhood="Centro"), ALL, 45_000)
    assert matches(prop, CatalogFilter(min_bedrooms=3), ALL, 45_000)
    assert not matches(prop, CatalogFilter(min_bedrooms=4), ALL, 45_000)
    assert matches(prop, CatalogFilter(max_price_cents=45_000), ALL, 45_000)
    assert not matches(prop, CatalogFilter(max_price_cents=44_999), ALL, 45_000)
    assert not matches(prop, CatalogFilter(max_price_cents=10**9), ALL, None)  # sem preço
