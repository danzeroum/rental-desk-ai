"""Limite de linhas da aba Imoveis configurável por `IMPORTER_MAX_PROPERTIES` (D116)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from functools import cache
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.adapters.link_checker import FakeLinkChecker
from app.core.config import (
    IMPORTER_MAX_PROPERTIES_CEILING,
    IMPORTER_MAX_PROPERTIES_DEFAULT,
    IMPORTER_MAX_PROPERTIES_FLOOR,
    ImporterSettings,
)
from app.importer.__main__ import main as importer_cli
from app.importer.analyze import analyze_workbook
from app.importer.listing_sample import build_listing_sample
from app.importer.model import WorkbookData
from app.importer.service import prepare_import
from app.importer.workbook import build_workbook
from tests.conftest import make_settings

TODAY = date(2026, 11, 21)


@cache
def _catalog(rows: int) -> bytes:
    """Planilha válida com `rows` imóveis de venda (códigos únicos, sem tarifas)."""
    base = build_listing_sample().properties[0]
    properties = [replace(base, code=f"V{n:05d}", title=f"Casa {n}") for n in range(1, rows + 1)]
    return build_workbook(WorkbookData(properties=properties))


def _too_many(limit: int) -> str:
    return f"mais de {limit} linhas preenchidas"


def _messages(content: bytes, **kwargs: int) -> list[str]:
    return [i.message for i in analyze_workbook(content, today=TODAY, **kwargs).errors]


# --- Padrão --------------------------------------------------------------------------------


def test_default_limit_is_3000(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IMPORTER_MAX_PROPERTIES", raising=False)
    assert IMPORTER_MAX_PROPERTIES_DEFAULT == 3000
    assert ImporterSettings().importer_max_properties == 3000
    assert make_settings().importer_max_properties == 3000


def test_default_accepts_a_catalog_above_the_old_1000_limit() -> None:
    report = analyze_workbook(_catalog(1551), today=TODAY)
    assert report.ok, [i.describe() for i in report.errors[:3]]
    assert len(report.data.properties) == 1551


def test_default_accepts_exactly_3000_and_rejects_3001() -> None:
    assert _messages(_catalog(3000)) == []
    assert _too_many(3000) in _messages(_catalog(3001))


# --- Limite vindo da configuração ----------------------------------------------------------


def test_explicit_limit_rejects_one_row_above() -> None:
    assert _messages(_catalog(100), max_properties=100) == []
    assert _too_many(100) in _messages(_catalog(101), max_properties=100)


def test_explicit_limit_above_default_accepts_3100() -> None:
    report = analyze_workbook(_catalog(3100), today=TODAY, max_properties=4000)
    assert report.ok and len(report.data.properties) == 3100


async def test_prepare_import_passes_the_limit_through() -> None:
    report = await prepare_import(
        _catalog(101), today=TODAY, link_checker=FakeLinkChecker(), max_properties=100
    )
    assert _too_many(100) in [i.message for i in report.errors]


def test_limit_only_applies_to_imoveis_sheet() -> None:
    """As outras abas mantêm o teto próprio do esquema."""
    from app.importer.schema import BLOQUEIOS, REGRAS, TARIFAS  # noqa: PLC0415

    assert (TARIFAS.max_rows, BLOQUEIOS.max_rows, REGRAS.max_rows) == (20000, 20000, 50)


# --- Variável de ambiente e trava defensiva ------------------------------------------------


@pytest.mark.parametrize("value", ["100", "4000", "10000"])
def test_env_override(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("IMPORTER_MAX_PROPERTIES", value)
    assert ImporterSettings().importer_max_properties == int(value)


@pytest.mark.parametrize("value", ["99", "0", "-1", "10001", "1000000", "tres mil"])
def test_env_outside_the_safe_range_fails_at_startup(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("IMPORTER_MAX_PROPERTIES", value)
    with pytest.raises(ValidationError, match="importer_max_properties"):
        ImporterSettings()


@pytest.mark.parametrize("value", [99, 10001])
def test_app_settings_refuse_unsafe_limit(value: int) -> None:
    with pytest.raises(ValidationError, match="importer_max_properties"):
        make_settings(importer_max_properties=value)


def test_safe_range_constants() -> None:
    assert (IMPORTER_MAX_PROPERTIES_FLOOR, IMPORTER_MAX_PROPERTIES_CEILING) == (100, 10000)


# --- Linha de comando `python -m app.importer check` ---------------------------------------


def test_cli_check_uses_env_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "catalogo.xlsx"
    path.write_bytes(_catalog(101))
    monkeypatch.setenv("IMPORTER_MAX_PROPERTIES", "100")
    assert importer_cli(["check", str(path)]) == 1
    assert _too_many(100) in capsys.readouterr().out
    monkeypatch.setenv("IMPORTER_MAX_PROPERTIES", "4000")
    assert importer_cli(["check", str(path)]) == 0
    assert "Planilha válida" in capsys.readouterr().out


def test_cli_check_refuses_unsafe_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "catalogo.xlsx"
    path.write_bytes(_catalog(10))
    monkeypatch.setenv("IMPORTER_MAX_PROPERTIES", "50")
    assert importer_cli(["check", str(path)]) == 2
    err = capsys.readouterr().err
    assert "IMPORTER_MAX_PROPERTIES" in err and "100" in err and "10000" in err
