"""Schema estrito do catálogo comercial (D130/D131)."""

from __future__ import annotations

from typing import Any

import pytest

from app.domain.comercial.catalogo import Maturidade, PoliticaPreco, Tier, parse_catalogo
from tests.unit.domain.comercial.conftest import PLANOS, REAL, com_preco, variante


def test_padrao_e_qualificar_primeiro() -> None:
    catalogo = parse_catalogo(REAL)
    assert catalogo.politica_preco.politica is PoliticaPreco.QUALIFICAR_PRIMEIRO
    assert catalogo.politica_preco.valor_entrada_mensal is None  # pendência humana, sem invenção


def test_campo_desconhecido_recusado() -> None:
    with pytest.raises(ValueError, match="Extra inputs"):
        parse_catalogo(variante(lambda d: d.update(campo_inventado="x")))


def test_politica_fora_do_enum_recusada() -> None:
    with pytest.raises(ValueError, match="politica"):
        parse_catalogo(variante(lambda d: d["politica_preco"].update(politica="negociar_livre")))


def test_tabela_aberta_sem_planos_recusada() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["politica_preco"].update(politica="tabela_aberta", planos_tabela=[])

    with pytest.raises(ValueError, match="planos_tabela"):
        parse_catalogo(variante(mutar))


def test_valor_em_centavos_inteiro_positivo() -> None:
    assert parse_catalogo(com_preco(valor=49700)).politica_preco.valor_entrada_mensal == 49700
    with pytest.raises(ValueError, match="greater than 0"):
        parse_catalogo(com_preco(valor=0))
    with pytest.raises(ValueError, match="valid integer"):
        parse_catalogo(variante(lambda d: d["politica_preco"].update(valor_entrada_mensal=497.5)))


def test_regex_invalida_recusada() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["nao_fazemos"][0]["gatilhos"] = ["(crm"]

    with pytest.raises(ValueError, match="gatilho inválido"):
        parse_catalogo(variante(mutar))


@pytest.mark.parametrize("texto", ["versao: [", "- só uma lista", ""])
def test_yaml_quebrado_ou_fora_do_formato_recusado(texto: str) -> None:
    with pytest.raises(ValueError, match="YAML"):
        parse_catalogo(texto)


def test_fonte_sem_o_proprio_percentual_recusada() -> None:
    with pytest.raises(ValueError, match="próprio percentual"):
        parse_catalogo(variante(lambda d: d["fontes_auditadas"][0].update(percentual=13)))


def test_faixas_de_porte_em_ordem() -> None:
    with pytest.raises(ValueError, match="media_ate"):
        parse_catalogo(variante(lambda d: d["triagem"].update(media_ate=10)))


# --- Maturidade (D130) ----------------------------------------------------------------------


def test_todo_item_declara_maturidade() -> None:
    catalogo = parse_catalogo(REAL)
    assert all(isinstance(item.maturidade, Maturidade) for item in catalogo.itens())

    def sem(d: dict[str, Any]) -> None:
        del d["capacidades_ativas"][0]["maturidade"]

    with pytest.raises(ValueError, match="maturidade"):
        parse_catalogo(variante(sem))


def test_maturidade_fora_do_enum_recusada() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["faq_sincronizado"][0]["maturidade"] = "quase_pronto"

    with pytest.raises(ValueError, match="maturidade"):
        parse_catalogo(variante(mutar))


# --- Kit Físico (D131) ----------------------------------------------------------------------


def test_cota_por_plano_e_zero_sem_plano() -> None:
    kit = parse_catalogo(REAL).kit_fisico_politica
    assert (kit.cota("basico"), kit.cota("carro_chefe"), kit.cota("escala")) == (0, 10, 25)
    assert kit.cota(None) == 0  # test-drive e tenant sem plano: nenhuma cota
    assert kit.cota("inventado") == 0
    assert kit.lotes_avulsos == (10, 20)
    assert kit.nome(Tier.CARRO_CHEFE) == "Carro-Chefe"


def test_aviso_de_frete_precisa_falar_do_cep() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["kit_fisico_politica"]["aviso_frete"] = "Entrega rápida para todo o Brasil."

    with pytest.raises(ValueError, match="CEP"):
        parse_catalogo(variante(mutar))


@pytest.mark.parametrize(
    ("campo", "valor", "erro"),
    [
        ("liberacao", "antes_do_pagamento", "liberacao"),
        ("frete", "gratis", "frete"),
        ("lotes_avulsos", [10, 0], "maior que zero"),
        ("capacidade_ids", [], "ao menos um ID"),
    ],
)
def test_politica_do_kit_estrita(campo: str, valor: object, erro: str) -> None:
    with pytest.raises(ValueError, match=erro):
        parse_catalogo(variante(lambda d: d["kit_fisico_politica"].update({campo: valor})))


def test_plano_repetido_no_kit_recusado() -> None:
    def mutar(d: dict[str, Any]) -> None:
        planos = d["kit_fisico_politica"]["planos"]
        planos.append(dict(planos[0]))

    with pytest.raises(ValueError, match="repetido"):
        parse_catalogo(variante(mutar))


def test_preco_de_plano_fora_do_kit_recusado() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["politica_preco"]["planos_tabela"] = PLANOS
        d["kit_fisico_politica"]["planos"] = d["kit_fisico_politica"]["planos"][:1]

    with pytest.raises(ValueError, match="fora do kit"):
        parse_catalogo(variante(mutar))
    catalogo = parse_catalogo(com_preco("tabela_aberta"))
    plano = catalogo.politica_preco.plano(Tier.ESCALA)
    assert plano is not None and plano.valor_mensal == 149700
