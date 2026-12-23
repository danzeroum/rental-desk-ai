"""Bloco N+1 — política zero-estimativa e higiene do conversor de catálogo (D053/D101).

Dados 100% sintéticos: cobre (a) o fim dos valores sintéticos de IPTU e condomínio (campos
ausentes ficam nulos, nunca inventados), (b) preservação fiel dos valores literais da origem,
(c) remoção de sobras de planilha no fim do título/bairro (lixo de UF tipo "- SP" e cidade
repetida), sem tocar em nomes legítimos.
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


def test_iptu_e_condominio_ausentes_ficam_nulos() -> None:
    p = prop(monthly_rent_cents=None, sale_price_cents=None, condo_fee_cents=None, iptu_cents=None)
    saida = convert_property(p, (), mode=Mode.HYBRID)
    assert saida.condo_fee_cents is None, "condomínio não pode ser gerado por heurística"
    assert saida.iptu_cents is None, "IPTU não pode ser gerado por heurística"


def test_encargos_nao_entram_no_rastro_de_estimados() -> None:
    p = prop(monthly_rent_cents=None, sale_price_cents=None, condo_fee_cents=None, iptu_cents=None)
    saida = convert_property(p, (), mode=Mode.HYBRID)
    conv = Conversion(p, saida)
    assert "iptu_cents" not in conv.estimados
    assert "condo_fee_cents" not in conv.estimados


def test_valor_literal_da_fonte_preservado() -> None:
    """Verdade da origem: valores literais permanecem exatamente como cadastrados."""
    p = prop(
        monthly_rent_cents=500_000,
        sale_price_cents=1_000_000_00,
        condo_fee_cents=10_000,
        iptu_cents=10_000,
    )
    saida = convert_property(p, (), mode=Mode.HYBRID)
    assert saida.condo_fee_cents == 10_000
    assert saida.iptu_cents == 10_000
    conv = Conversion(p, saida)
    assert conv.estimados == ()


# --- higienização fiel do bairro contaminado (hauz-riviera, D101/N+1) --------


def test_bairro_contaminado_perde_logradouro_modulo_e_codigo() -> None:
    casos = {
        # sai logradouro, módulo e código interno; fica o trecho legítimo + cidade
        "Passeio Maracá, Riviera de São Lourenço, Bertioga, SP / 16M4URB | Módulo 07": (
            "Riviera de São Lourenço, Bertioga"
        ),
        "Alameda das Conchas, Riviera Módulo 06": "Riviera",
        "Rua Largo do Maracai, Riviera de São Lourenço | Módulo 08": "Riviera de São Lourenço",
        # ruidos cosméticos continuam removidos como antes
        "Centro, Bertioga - SP": "Centro",
        "Jardim Indaiá": "Jardim Indaiá",  # nome legítimo intacto
    }
    for bruto, esperado in casos.items():
        p = prop(neighborhood=bruto, title="Casa")
        saida = convert_property(p, (), mode=Mode.HYBRID)
        assert saida.neighborhood == esperado


def test_lote_de_conversao_nao_estima_encargos() -> None:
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
    campos = eventos[0]["campos"]
    assert "iptu_cents" not in campos
    assert "condo_fee_cents" not in campos
