"""Fase N+2 - conector VRSync: parser streaming e camada pura (S5/D101)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.services.vrsync.adapter import AdapterError, parse_feed_stream
from app.services.vrsync.catalogo import (
    HASH_ALGORITHM,
    SOURCE_KIND_XML_FEED,
    SYNC_DOMAIN_CATALOGO,
    bairro_publico,
    hash_item,
    item_payload,
    texto_publico,
)

FIX = Path(__file__).resolve().parents[3] / "fixtures" / "vrsync_n2"
MAX = 30_000_000
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def _ler(nome: str) -> list[dict[str, Any]]:
    return parse_feed_stream((FIX / nome).read_bytes(), max_bytes=MAX)[0]


def test_feed_ok_dois_imoveis() -> None:
    itens = _ler("feed_ok.xml")
    assert [i["ref"] for i in itens] == ["CASA001", "CASA002"]
    venda, locacao = itens
    assert venda["modalities"] == ["venda"]
    assert venda["price_sale"] == Decimal("450000")
    assert venda["iptu_monthly"] == Decimal("150.00")
    assert locacao["modalities"] == ["locacao_anual"]
    assert locacao["price_rent_yearly"] == Decimal("24000")


def test_nulos_numerais_ausentes_ficam_nao_zero() -> None:
    itens = _ler("feed_nulos.xml")
    assert len(itens) == 1
    item = itens[0]
    assert item["bedrooms"] is None and item["capacity"] is None
    payload = item_payload(item, synced_at=NOW)
    # A regra de ouro: ausente nao vira zero.
    assert payload["sale_price_cents"] is None
    assert payload["monthly_rent_cents"] is None
    assert payload["condo_fee_cents"] is None


def test_quirk_milhares_e_iptu_anual() -> None:
    item = _ler("feed_quirk.xml")[0]
    assert item["condo_fee"] == Decimal("1234.56")
    assert item["iptu_monthly"] == Decimal("83.33")
    assert item["neighborhood"] == "São Pedro"


def test_preco_em_centavos() -> None:
    item = _ler("feed_ok.xml")[0]
    payload = item_payload(item, synced_at=NOW)
    assert payload["sale_price_cents"] == 45_000_000
    assert payload["external_ref"] == "CASA001"
    assert payload["sync_domain"] == SYNC_DOMAIN_CATALOGO
    assert payload["source_kind"] == SOURCE_KIND_XML_FEED


def test_titulo_saneado_contaminacao_de_codigo_proprio() -> None:
    titulo = texto_publico("Casa IVV14L frente mar", prop_code="IVV14L")
    assert titulo is None or "ivv14l" not in titulo.lower()


def test_bairro_privado_desaparece() -> None:
    assert bairro_publico("Código interno IVV14L", None, None) is None
    assert bairro_publico("Centro", None, None) == "Centro"


def test_hash_estavel_entre_chamadas() -> None:
    payload = item_payload(_ler("feed_ok.xml")[0], synced_at=NOW)
    h1 = hash_item(payload)
    h2 = hash_item(dict(payload))
    assert h1 == h2 and len(h1) == 64


def test_hash_muda_quando_qualquer_campo_muda() -> None:
    base = item_payload(_ler("feed_ok.xml")[0], synced_at=NOW)
    alterado = {**base, "bedrooms": (base["bedrooms"] or 0) + 1}
    assert hash_item(base) != hash_item(alterado)


def test_hash_algoritmo_registrado() -> None:
    assert HASH_ALGORITHM.startswith("sha256")


def test_raiz_errada_recusada() -> None:
    with pytest.raises(AdapterError, match="não é um feed"):
        parse_feed_stream(b"<NaoSouFeed/>", max_bytes=MAX)


def test_lista_sem_listing_id_conta_sem_ref() -> None:
    data = b"<ListingDataFeed><Listing><Type>sale</Type></Listing></ListingDataFeed>"
    _, stats = parse_feed_stream(data, max_bytes=MAX)
    assert stats["sem_ref"] == 1 and stats["ok"] == 0


def test_xxe_recusado() -> None:
    xxe_path = Path(__file__).resolve().parents[3] / "fixtures" / "vrsync" / "feed_xxe.xml"
    with pytest.raises(AdapterError, match="DTD"):
        parse_feed_stream(xxe_path.read_bytes(), max_bytes=MAX)


def test_teto_descomprimido_respeitado() -> None:
    big = b"<ListingDataFeed>" + b"x" * 2000 + b"</ListingDataFeed>"
    with pytest.raises(AdapterError, match="passa de"):
        parse_feed_stream(big, max_bytes=100)
