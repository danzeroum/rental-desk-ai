"""Planilha com imóveis de venda e locação anual (D052)."""

from __future__ import annotations

import io
from datetime import date

from openpyxl import load_workbook

from app.domain.catalog import PropertyType
from app.domain.modality import Modality
from app.importer.analyze import analyze_workbook
from app.importer.listing_sample import build_listing_sample
from app.importer.workbook import build_workbook
from tests.unit.importer.test_validate import house, only, run

TODAY = date(2026, 12, 4)


def listing(**overrides: object) -> dict[str, object]:
    row = house(codigo="LT01", capacidade_max=None, modalidades="Venda, Locação anual",
                tipo="Apto", valor_venda=850000, aluguel_mensal=4500, condominio_mensal="900,00",
                iptu_mensal=150, mobiliado="Sim")  # fmt: skip
    row.update(overrides)
    return row


def test_sale_and_rent_property_without_capacity_or_rates() -> None:
    report = run(imoveis=[listing()], tarifas=[])
    assert report.ok, [i.describe() for i in report.issues]
    assert report.warnings == []  # sem tarifa não é aviso para quem não é temporada
    (prop,) = report.data.properties
    assert prop.modalities == (Modality.LOCACAO_ANUAL, Modality.VENDA)
    assert prop.property_type is PropertyType.APARTAMENTO and prop.max_guests is None
    assert (prop.sale_price_cents, prop.monthly_rent_cents) == (85_000_000, 450_000)
    assert (prop.condo_fee_cents, prop.iptu_cents, prop.furnished) == (90_000, 15_000, True)


def test_each_modality_requires_its_own_data() -> None:
    sale = only(run(imoveis=[listing(valor_venda=None)], tarifas=[]).errors)
    assert (sale.column, sale.message) == ("valor_venda", "venda precisa do valor de venda")
    rent = only(run(imoveis=[listing(aluguel_mensal=None)], tarifas=[]).errors)
    assert rent.column == "aluguel_mensal"
    season = only(run(imoveis=[house(capacidade_max=None)]).errors)
    assert season.column == "capacidade_max" and "temporada" in season.message


def test_unknown_modality_or_type_is_an_error() -> None:
    bad = only(run(imoveis=[listing(modalidades="aluguel")], tarifas=[]).errors)
    assert bad.column == "modalidades"
    kind = only(run(imoveis=[listing(tipo="castelo")], tarifas=[]).errors)
    assert kind.column == "tipo"


def test_old_spreadsheet_stays_season_only() -> None:
    report = run()
    assert report.ok and report.data.properties[0].modalities == (Modality.TEMPORADA,)


def test_listing_workbook_round_trips_without_rates_sheet() -> None:
    content = build_workbook(build_listing_sample())
    wb = load_workbook(io.BytesIO(content))
    del wb["Tarifas"]
    out = io.BytesIO()
    wb.save(out)
    report = analyze_workbook(out.getvalue(), today=TODAY)
    assert report.ok, [i.describe() for i in report.errors]
    assert "Tarifas: aba 'Tarifas' não encontrada" in [i.describe() for i in report.warnings]
    assert report.data.properties == build_listing_sample().properties
