"""Schema estrito do catálogo comercial (D128)."""

from __future__ import annotations

import pytest

from app.domain.comercial.catalogo import CATALOGO_PATH, PoliticaPreco, parse_catalogo
from tests.unit.domain.comercial.conftest import com_preco

REAL = CATALOGO_PATH.read_text(encoding="utf-8")


def test_padrao_e_qualificar_primeiro() -> None:
    assert parse_catalogo(REAL).politica_preco.politica is PoliticaPreco.QUALIFICAR_PRIMEIRO


def test_campo_desconhecido_recusado() -> None:
    with pytest.raises(ValueError, match="Extra inputs"):
        parse_catalogo(REAL + '\ncampo_inventado = "x"\n')


def test_politica_fora_do_enum_recusada() -> None:
    with pytest.raises(ValueError, match="politica"):
        parse_catalogo(REAL.replace('"qualificar_primeiro"', '"negociar_livre"', 1))


def test_tabela_aberta_sem_planos_recusada() -> None:
    texto = (
        com_preco("tabela_aberta").split("[[politica_preco.planos_tabela]]")[0]
        + (REAL[REAL.index("[triagem]") :])
    )
    with pytest.raises(ValueError, match="planos_tabela"):
        parse_catalogo(texto)


def test_valor_em_centavos_inteiro_positivo() -> None:
    assert parse_catalogo(com_preco(valor=49700)).politica_preco.valor_entrada_mensal == 49700
    with pytest.raises(ValueError, match="greater than 0"):
        parse_catalogo(com_preco(valor=0))
    with pytest.raises(ValueError, match="valid integer"):
        parse_catalogo(
            com_preco().replace("valor_entrada_mensal = 49700", "valor_entrada_mensal = 497.5")
        )


def test_regex_invalida_recusada() -> None:
    with pytest.raises(ValueError, match="gatilho inválido"):
        parse_catalogo(REAL.replace(r"'\bcrm\b'", "'(crm'", 1))


def test_toml_quebrado_recusado() -> None:
    with pytest.raises(ValueError, match="TOML inválido"):
        parse_catalogo("versao = ")


def test_fonte_sem_o_proprio_percentual_recusada() -> None:
    with pytest.raises(ValueError, match="próprio percentual"):
        parse_catalogo(REAL.replace("percentual = 54", "percentual = 13", 1))


def test_faixas_de_porte_em_ordem() -> None:
    with pytest.raises(ValueError, match="media_ate"):
        parse_catalogo(REAL.replace("media_ate = 300", "media_ate = 10", 1))
