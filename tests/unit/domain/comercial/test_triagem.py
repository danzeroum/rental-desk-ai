"""Triagem suave e origem (D128)."""

from __future__ import annotations

import pytest

from app.domain.comercial.catalogo import Catalogo
from app.domain.comercial.motor import Contexto, Ficha, responder
from app.domain.comercial.triagem import (
    MAX_PERGUNTAS,
    Campo,
    Dados,
    Dor,
    Origem,
    Perfil,
    Porte,
    extrair,
    origem_da_primeira,
    porte_por_numero,
    proxima_pergunta,
)


def _extrair(catalogo: Catalogo, texto: str, ultima: Campo | None = None) -> Dados:
    return extrair(texto, Dados(), catalogo.triagem, ultima_pergunta=ultima)


def test_extrai_do_dialogo_natural(catalogo: Catalogo) -> None:
    dados = _extrair(
        catalogo,
        "Somos uma imobiliária em Cidade Sintética/SC, uns 120 imóveis no CRM que manda XML "
        "pro portal, e perdemos cliente de noite",
    )
    assert dados.cidade_regiao == "Cidade Sintética/SC"
    assert dados.porte_carteira is Porte.MEDIA
    assert dados.perfil_operacao is Perfil.A_XML_SITE
    assert dados.dor_principal is Dor.FORA_DO_HORARIO
    assert dados.completa


@pytest.mark.parametrize(
    ("imoveis", "porte"),
    [
        (1, Porte.PEQUENA),
        (50, Porte.PEQUENA),
        (51, Porte.MEDIA),
        (300, Porte.MEDIA),
        (301, Porte.GRANDE),
    ],
)
def test_porte_nos_limites(catalogo: Catalogo, imoveis: int, porte: Porte) -> None:
    assert porte_por_numero(imoveis, catalogo.triagem) is porte


def test_resposta_curta_vale_para_a_pergunta_feita(catalogo: Catalogo) -> None:
    assert _extrair(catalogo, "Vila Exemplo", Campo.CIDADE).cidade_regiao == "Vila Exemplo"
    assert _extrair(catalogo, "uns 80", Campo.PORTE).porte_carteira is Porte.MEDIA
    assert _extrair(catalogo, "2 mil", Campo.PORTE).porte_carteira is Porte.GRANDE
    assert (
        _extrair(catalogo, "uns 80").porte_carteira is None
    )  # sem pergunta, número solto não vale


def test_perfil_b(catalogo: Catalogo) -> None:
    assert _extrair(
        catalogo, "a gente posta no Instagram e controla em planilha"
    ).perfil_operacao is (Perfil.B_MANUAL_REDES)


def test_nao_apaga_o_que_ja_sabia(catalogo: Catalogo) -> None:
    antes = Dados("Cidade A", Porte.PEQUENA, Perfil.B_MANUAL_REDES, Dor.VOLUME_DE_MENSAGENS)
    assert (
        extrair(
            "somos de Cidade B com 900 imóveis no site",
            antes,
            catalogo.triagem,
            ultima_pergunta=None,
        )
        == antes
    )


@pytest.mark.parametrize(
    ("texto", "origem"),
    [
        ("Olá! #origem:landing quero saber mais", Origem.LANDING),
        ("#origem=grupo_social oi", Origem.GRUPO_SOCIAL),
        ("Oi, um amigo me indicou vocês", Origem.INDICACAO),
        ("vi no grupo de corretores", Origem.GRUPO_SOCIAL),
        ("recebi o contato de vocês e queria entender", Origem.PROSPECCAO_DIRETA),
        ("vi o site de vocês", Origem.LANDING),
        ("oi", Origem.OUTRO),
        ("#origem:inventada oi", Origem.OUTRO),
    ],
)
def test_origem_whitelist(texto: str, origem: Origem) -> None:
    assert origem_da_primeira(texto) is origem


def test_no_maximo_tres_perguntas(ctx: Contexto) -> None:
    ficha = Ficha()
    perguntas: list[Campo] = []
    for texto in ("oi", "hum", "não sei", "ok", "e aí?"):
        r = responder(texto, ficha, ctx)
        if r.pergunta:
            perguntas.append(r.pergunta)
        feitas = ficha.perguntas_feitas | ({r.pergunta} if r.pergunta else set())
        ficha = Ficha(r.dados, frozenset(feitas), r.pergunta, False)
    assert perguntas == [Campo.CIDADE, Campo.PORTE, Campo.PERFIL]
    assert len(perguntas) == MAX_PERGUNTAS


def test_so_pergunta_o_que_falta() -> None:
    dados = Dados("Cidade A", None, Perfil.A_XML_SITE)
    assert proxima_pergunta(dados, frozenset()) is Campo.PORTE
    assert proxima_pergunta(dados, frozenset({Campo.PORTE})) is None
    assert proxima_pergunta(Dados("C", Porte.GRANDE, Perfil.A_XML_SITE), frozenset()) is None
