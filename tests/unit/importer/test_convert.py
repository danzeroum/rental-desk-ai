"""Conversão de catálogo de demonstração: temporada → venda e locação anual (D053)."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import date

from app.domain.catalog import PropertyType
from app.domain.modality import Modality
from app.importer.convert import (
    RENT_MAX,
    RENT_MIN,
    SALE_MAX,
    SALE_MIN,
    Mode,
    base_daily_cents,
    convert_catalog,
    convert_property,
    infer_type,
    modalities_for,
)
from app.importer.listing_sample import build_listing_sample
from app.importer.sample import build_sample

SAMPLE = build_sample(2026)
HOUSE = SAMPLE.properties[0]


def test_values_are_realistic_rounded_and_deterministic() -> None:
    converted = convert_property(HOUSE, SAMPLE.rates)
    assert converted == convert_property(HOUSE, SAMPLE.rates)  # mesmo resultado sempre
    assert Modality.TEMPORADA not in converted.modalities
    rent, sale = converted.monthly_rent_cents, converted.sale_price_cents
    assert rent is not None and sale is not None
    assert RENT_MIN <= rent <= RENT_MAX and rent % 10_000 == 0  # centenas de reais
    assert SALE_MIN <= sale <= SALE_MAX and sale % 100_000 == 0  # milhares de reais
    # Política zero-estimativa: encargos nunca são gerados na conversão
    assert converted.iptu_cents is None and converted.condo_fee_cents is None
    assert converted.property_type is PropertyType.CASA
    assert (converted.code, converted.title, converted.max_guests) == (
        HOUSE.code, HOUSE.title, HOUSE.max_guests,
    )  # fmt: skip


def test_rent_follows_the_daily_rate() -> None:
    cheap = replace(HOUSE, code="X1")
    rates = [replace(r, property_code="X1", daily_cents=10_000) for r in SAMPLE.rates[:2]]
    assert base_daily_cents(cheap, rates, PropertyType.CASA) == 10_000
    assert convert_property(cheap, rates).monthly_rent_cents == RENT_MIN  # piso
    pricey = [replace(r, daily_cents=900_000) for r in rates]
    assert convert_property(cheap, pricey).monthly_rent_cents == RENT_MAX  # teto
    no_rates = replace(HOUSE, code="X2", bedrooms=3)
    assert base_daily_cents(no_rates, [], PropertyType.CASA) == 75_000
    assert base_daily_cents(no_rates, [], PropertyType.APARTAMENTO) == 60_000


def test_type_inferred_from_title_sem_estimar_encargos() -> None:
    flat = replace(HOUSE, code="AP1", title="Apartamento Frente Mar")
    assert infer_type(flat) is PropertyType.APARTAMENTO
    assert infer_type(replace(HOUSE, title="Cobertura Duplex")) is PropertyType.APARTAMENTO
    assert infer_type(replace(HOUSE, title="Lote no Centro")) is PropertyType.TERRENO
    assert infer_type(replace(HOUSE, title="Refúgio Azul")) is PropertyType.CASA  # sem pista
    # Apartamento e imóvel em condomínio: tipo detectado, nenhum encargo inventado
    converted = convert_property(flat, [])
    assert converted.property_type is PropertyType.APARTAMENTO
    assert converted.condo_fee_cents is None and converted.iptu_cents is None
    in_condo = convert_property(replace(HOUSE, code="C1", neighborhood="Condomínio Morada"), [])
    assert in_condo.condo_fee_cents is None


def test_hybrid_split_and_fixed_modes() -> None:
    codes = [f"IM{i:04d}" for i in range(2000)]
    split = Counter(modalities_for(code, Mode.HYBRID) for code in codes)
    assert 0.55 < split[(Modality.VENDA,)] / 2000 < 0.65
    assert 0.20 < split[(Modality.LOCACAO_ANUAL,)] / 2000 < 0.30
    assert 0.10 < split[(Modality.LOCACAO_ANUAL, Modality.VENDA)] / 2000 < 0.20
    assert modalities_for("IM0001", Mode.SALE) == (Modality.VENDA,)
    assert modalities_for("IM0001", Mode.ANNUAL) == (Modality.LOCACAO_ANUAL,)


def test_idempotent_and_keeps_registered_prices() -> None:
    first = [c.after for c in convert_catalog(SAMPLE.properties, SAMPLE.rates)]
    again = convert_catalog(first, SAMPLE.rates)
    assert not any(c.changed for c in again)  # segunda rodada não muda nada
    listing = build_listing_sample().properties
    assert not any(c.changed for c in convert_catalog(listing, []))  # já tem venda/locação
    priced = replace(HOUSE, code="P1", sale_price_cents=99_900_000)
    assert convert_property(priced, []).sale_price_cents == 99_900_000  # preço existente fica
    assert date(2026, 12, 4)  # (datas não entram na conversão)
