"""Bloco C — higiene do conversor de catálogo de demonstração (D053/D101).

Dados 100% sintéticos: cobre (a) rastro dos valores estimados para a operação, (b) remoção de
sobras de planilha no fim do título/bairro (lixo de UF tipo "- SP" e cidade repetida), sem
tocar em nomes legítimos.
"""

from __future__ import annotations

import typing

import structlog

from app.domain.catalog import PropertyData
from app.importer.convert import Conversion, Mode, convert_catalog, convert_property


@typing.no_type_check
def prop(**over: object) -> PropertyData:
    base: dict[str, object] = {
        "code": "DEMO01",
        "title": "Apartamento com 5 dormitórios- SP",
        "neighborhood": "Centro, Bertioga - SP",
        "photos_url": "https://f/demo01",
        "max_guests": 6,
        "bedrooms": 3,
        "suites": 1,
        "bathrooms": 2,
        "parking_spots": 1,
        "has_pool": None,
        "accepts_pets": None,
        "allows_parties": None,
        "ac_in_bedrooms": None,
        "has_wifi": None,
        "has_barbecue": None,
        "beach_distance_m": None,
        "public_notes": "Imóvel em Condomínio Fechado de demostração",
    }
    return PropertyData(**{**base, **over})


def test_titulo_perde_o_sufixo_de_uf_sem_trocar_o_resto() -> None:
    saida = convert_property(prop(), (), mode=Mode.HYBRID)
    assert saida.title == "Apartamento com 5 dormitórios"


def test_bairro_perde_a_cidade_com_uf_repetida() -> None:
    saida = convert_property(prop(), (), mode=Mode.HYBRID)
    assert saida.neighborhood == "Centro"


def test_nomes_legitimos_nao_sao_truncados() -> None:
    ok = prop(title="Casa da Riviera", neighborhood="Riviera de São Lourenço")
    saida = convert_property(ok, (), mode=Mode.HYBRID)
    assert saida.title == "Casa da Riviera"
    assert saida.neighborhood == "Riviera de São Lourenço"


def test_rastro_de_valores_estimados_para_a_operacao() -> None:
    p = prop(monthly_rent_cents=None, sale_price_cents=None, condo_fee_cents=None, iptu_cents=None)
    saida = convert_property(p, (), mode=Mode.HYBRID)
    conv = Conversion(p, saida)
    assert conv.estimados  # condomínio/IPITU gerados por heurística
    for campo in conv.estimados:
        assert getattr(p, campo) is None and getattr(saida, campo) is not None


def test_campos_da_fonte_nao_sao_marcaados_como_estimados() -> None:
    p = prop(
        monthly_rent_cents=500_000,
        sale_price_cents=1_000_000_00,
        condo_fee_cents=1_500,
        iptu_cents=400,
    )
    conv = Conversion(p, p)
    assert conv.estimados == ()


def test_lote_de_conversao_registra_os_campos_estimados() -> None:
    itens = [
        prop(
            code="DEMO01",
            monthly_rent_cents=None,
            sale_price_cents=None,
            condo_fee_cents=None,
            iptu_cents=None,
        )
    ]
    with structlog.testing.capture_logs() as logs:
        out = convert_catalog(itens, (), mode=Mode.HYBRID)
    assert len(out) == 1
    eventos = [e for e in logs if e.get("event") == "conversao_valores_estimados"]
    assert eventos, "rastro para a operação não foi emitido"
    assert "iptu_cents" in eventos[0]["campos"]
