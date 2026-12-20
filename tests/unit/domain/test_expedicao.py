"""Máquina de estados do envelope do Kit Físico pelos Correios (D130/D131)."""

from __future__ import annotations

import itertools

import pytest

from app.domain.expedicao import (
    ABERTOS,
    AVISO_PRAZO,
    MODALIDADES,
    ROTULOS,
    TRANSICOES,
    Modalidade,
    StatusExpedicao,
    TransicaoInvalidaError,
    normalizar_rastreio,
    pode,
    validar,
)

S = StatusExpedicao
RASTREIO = "AA123456789BR"  # formato S10 sintético


def test_caminho_feliz_ate_entregue() -> None:
    caminho = [
        S.AGUARDANDO_PAGAMENTO, S.PAGO_AGUARDANDO_SELECAO, S.LOTE_PRONTO, S.POSTADO_CORREIOS,
        S.ENTREGUE,
    ]  # fmt: skip
    for atual, nova in itertools.pairwise(caminho):
        assert pode(atual, nova), (atual, nova)


def test_entregue_e_final_e_nao_volta() -> None:
    assert TRANSICOES[S.ENTREGUE] == frozenset()
    assert S.ENTREGUE not in ABERTOS
    for nova in S:
        assert not pode(S.ENTREGUE, nova)


@pytest.mark.parametrize(
    ("atual", "nova"),
    [
        (S.AGUARDANDO_PAGAMENTO, S.LOTE_PRONTO),  # sem pagamento não imprime
        (S.AGUARDANDO_PAGAMENTO, S.POSTADO_CORREIOS),
        (S.PAGO_AGUARDANDO_SELECAO, S.POSTADO_CORREIOS),  # pula o lote
        (S.LOTE_PRONTO, S.ENTREGUE),  # entregue sem postagem
        (S.POSTADO_CORREIOS, S.PAGO_AGUARDANDO_SELECAO),  # volta no tempo
    ],
)
def test_transicoes_proibidas(atual: S, nova: S) -> None:
    assert not pode(atual, nova)
    with pytest.raises(TransicaoInvalidaError):
        validar(atual, nova, rastreio=RASTREIO, modalidade=Modalidade.PAC)


def test_excecoes_voltam_para_lote_pronto() -> None:
    assert pode(S.POSTADO_CORREIOS, S.EXTRAVIADO_DEVOLVIDO)
    assert pode(S.EXTRAVIADO_DEVOLVIDO, S.LOTE_PRONTO)
    assert pode(S.PAGO_AGUARDANDO_SELECAO, S.ENDERECO_INCOMPLETO)
    assert pode(S.ENDERECO_INCOMPLETO, S.LOTE_PRONTO)
    assert not pode(S.ENDERECO_INCOMPLETO, S.POSTADO_CORREIOS)


def test_status_desconhecido_nunca_passa() -> None:
    assert not pode("inventado", S.LOTE_PRONTO)
    assert not pode(S.LOTE_PRONTO, "inventado")


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("AA123456789BR", "AA123456789BR"),
        ("aa 123.456.789-br", "AA123456789BR"),
        ("AA12345678BR", None),
        ("123456789BR", None),
        ("AA123456789B", None),
        ("", None),
    ],
)
def test_rastreio_no_padrao_s10(bruto: str, esperado: str | None) -> None:
    assert normalizar_rastreio(bruto) == esperado


def test_postado_exige_rastreio_e_modalidade() -> None:
    with pytest.raises(TransicaoInvalidaError, match="rastreio"):
        validar(S.LOTE_PRONTO, S.POSTADO_CORREIOS, rastreio="123", modalidade=Modalidade.PAC)
    with pytest.raises(TransicaoInvalidaError, match="modalidade"):
        validar(S.LOTE_PRONTO, S.POSTADO_CORREIOS, rastreio=RASTREIO, modalidade="drone")
    status, codigo, mod = validar(
        S.LOTE_PRONTO, S.POSTADO_CORREIOS, rastreio="aa123456789br", modalidade="correios_pac"
    )
    assert (status, codigo, mod) == (S.POSTADO_CORREIOS, RASTREIO, Modalidade.PAC)


def test_outras_etapas_ignoram_rastreio() -> None:
    assert validar(S.POSTADO_CORREIOS, S.ENTREGUE, rastreio=RASTREIO) == (S.ENTREGUE, None, None)


def test_rotulos_cobrem_tudo_e_aviso_nao_promete_prazo() -> None:
    assert set(ROTULOS) == set(S)
    assert set(MODALIDADES) == set(Modalidade)
    assert "CEP" in AVISO_PRAZO and "não são prazo do software" in AVISO_PRAZO
    for termo in ("garantid", "grátis", "dias úteis"):
        assert termo not in AVISO_PRAZO.lower()
