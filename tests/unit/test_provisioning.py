"""Funções puras do `provision-demo` (D119): perfil, detecção do catálogo, modalidades e
validade do test-drive. Sem banco; o catálogo vem dos fixtures fictícios."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app import provisioning as prov
from app.adapters.feed_fetch import FakeFeedFetcher
from app.domain.modality import Modality

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
XLSX = FIXTURES / "provision_demo" / "catalogo_venda_locacao.xlsx"
VALID_PROFILE = FIXTURES / "provision_demo" / "perfil_valido.json"
INVALID_PROFILE = FIXTURES / "provision_demo" / "perfil_invalido.json"
LIMITS = prov.Limits(3000, 30 * 1024 * 1024)
TODAY = date(2026, 12, 17)


def _json(tmp_path: Path, data: object, name: str = "perfil.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --- Perfil ---------------------------------------------------------------------------------


def test_profile_maps_fields_and_keeps_email_out() -> None:
    profile = prov.load_profile(VALID_PROFILE)

    assert profile.name == "Imobiliária Exemplo Litoral"
    assert profile.institutional["creci"] == "J-00000 (fictício)"
    assert profile.institutional["office_address"] == "Rua Fictícia, 100 - Centro"
    assert profile.institutional["contact_phone"] == "(00) 0000-0000"
    assert "email" not in json.dumps(profile.institutional)
    assert profile.not_stored == ("email",)
    assert profile.broker_hours is not None
    assert profile.broker_hours["0"] == [["09:00", "18:00"]]


def test_profile_absent_is_empty() -> None:
    assert prov.load_profile(None) == prov.Profile(None, {}, None, ())


def test_profile_with_unknown_key_fails() -> None:
    with pytest.raises(prov.ProvisionError, match="chave desconhecida: comissao"):
        prov.load_profile(INVALID_PROFILE)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"creci": "x" * 201}, "até 200 caracteres"),
        ({"creci": 123}, "precisam ser texto"),
        ({"razao_social": 1}, "razao_social precisa ser texto"),
        ({"horarios_semana": {"0": [["18:00", "09:00"]]}}, "horarios_semana"),
        ({"horarios_semana": [1]}, "horarios_semana precisa ser"),
        ([1, 2], "objeto JSON"),
    ],
)
def test_profile_invalid_values_fail(tmp_path: Path, data: object, message: str) -> None:
    with pytest.raises(prov.ProvisionError, match=message):
        prov.load_profile(_json(tmp_path, data))


def test_profile_not_json_or_missing_fails(tmp_path: Path) -> None:
    broken = tmp_path / "quebrado.json"
    broken.write_text("{nao é json", encoding="utf-8")
    with pytest.raises(prov.ProvisionError, match="JSON válido"):
        prov.load_profile(broken)
    with pytest.raises(prov.ProvisionError, match=r"perfil não encontrado: sumiu\.json"):
        prov.load_profile(tmp_path / "sumiu.json")


def test_profile_too_large_fails(tmp_path: Path) -> None:
    big = tmp_path / "grande.json"
    big.write_text(json.dumps({"creci": "x"}) + " " * prov.MAX_PROFILE_BYTES, encoding="utf-8")
    with pytest.raises(prov.ProvisionError, match="64 KB"):
        prov.load_profile(big)


# --- Detecção do catálogo -------------------------------------------------------------------


def test_detect_url_keeps_link_out_of_repr() -> None:
    source = prov.detect_catalog("  https://crm.example.com/feed.xml?token=abc123  ")

    assert source.kind == prov.SOURCE_VRSYNC_URL
    assert source.url == "https://crm.example.com/feed.xml?token=abc123"
    assert "abc123" not in repr(source)


@pytest.mark.parametrize("raw", ["file:///etc/passwd", "ftp://example.com/feed.xml"])
def test_detect_other_schemes_fail(raw: str) -> None:
    with pytest.raises(prov.ProvisionError, match="só com http:// ou https://"):
        prov.detect_catalog(raw)


def test_detect_local_files(tmp_path: Path) -> None:
    xml = tmp_path / "feed.XML"
    xml.write_bytes(b'<?xml version="1.0"?><ListingDataFeed/>')

    assert prov.detect_catalog(str(XLSX)).kind == prov.SOURCE_XLSX
    assert prov.detect_catalog(str(xml)).kind == prov.SOURCE_VRSYNC_FILE


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("planilha.xml", None, "a extensão diz .xml mas o conteúdo é planilha .xlsx"),
        ("feed.xlsx", b"<?xml version='1.0'?><a/>", "a extensão diz .xlsx mas o conteúdo é XML"),
        ("feed.xml", b"nome;preco\n", "a extensão diz .xml mas o conteúdo é outro formato"),
        ("dados.csv", b"a,b\n", r"formato não suportado \(.csv\)"),
        ("semext", b"a", r"formato não suportado \(sem extensão\)"),
    ],
)
def test_detect_mismatch_fails(
    tmp_path: Path, name: str, content: bytes | None, message: str
) -> None:
    path = tmp_path / name
    path.write_bytes(XLSX.read_bytes() if content is None else content)
    with pytest.raises(prov.ProvisionError, match=message):
        prov.detect_catalog(str(path))


def test_detect_missing_file_names_only_the_file(tmp_path: Path) -> None:
    with pytest.raises(prov.ProvisionError) as exc:
        prov.detect_catalog(str(tmp_path / "sumiu.xlsx"))
    assert str(exc.value) == "catálogo não encontrado: sumiu.xlsx"


# --- Modalidades ----------------------------------------------------------------------------


async def _catalog() -> prov.Catalog:
    source = prov.detect_catalog(str(XLSX))
    return await prov.load_catalog(source, today=TODAY, limits=LIMITS, fetcher=FakeFeedFetcher())


async def test_modalities_omitted_follow_the_catalog() -> None:
    catalog = await _catalog()

    assert catalog.by_modality["temporada"] == 0
    assert prov.choose_modalities(catalog, None) == catalog.available
    assert prov.choose_modalities(catalog, "  ") == catalog.available
    assert Modality.TEMPORADA not in catalog.available


async def test_modalities_subset_is_kept() -> None:
    catalog = await _catalog()
    first = catalog.available[0]

    assert prov.choose_modalities(catalog, first.value) == (first,)


async def test_modality_without_valid_property_fails() -> None:
    catalog = await _catalog()
    with pytest.raises(prov.ProvisionError, match=r"modalidade sem imóvel válido.*temporada"):
        prov.choose_modalities(catalog, "temporada")
    with pytest.raises(prov.ProvisionError, match="use temporada, locacao_anual"):
        prov.choose_modalities(catalog, "aluguel_mensal")


# --- Test-drive -----------------------------------------------------------------------------


def test_link_settings_maps_days_to_validity() -> None:
    settings = prov.link_settings("Exemplo", 3, "apresentacao", 50)

    assert settings.validity.key == "3d"
    assert settings.max_messages == 50
    assert settings.label == "Test-drive Exemplo"


@pytest.mark.parametrize(
    ("days", "mode", "limit", "message"),
    [
        (5, "cliente", 200, "aceita 3 ou 7"),
        (7, "cliente", 5, ""),
        (7, "outro", 200, ""),
    ],
)
def test_link_settings_invalid_fail(days: int, mode: str, limit: int, message: str) -> None:
    with pytest.raises(prov.ProvisionError, match=message):
        prov.link_settings("Exemplo", days, mode, limit)
