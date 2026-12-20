"""Portão anti-vaporware (D130): `catalogo_comercial.yaml ↔ marketing/CAPACIDADES.md`.

Quebra o CI se o catálogo comercial citar ID inexistente, declarar maturidade sem lastro na
matriz (capacidade inativa vendida como ativa) ou trouxer termo proibido. Os testes negativos
provam que a conferência pega cada tipo de erro.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.domain.comercial.capacidades import (
    STATUS_ATIVOS,
    TERMOS_PORTAO_3,
    ler_matriz,
    problemas_do_vinculo,
)
from app.domain.comercial.catalogo import TERMOS_OBRIGATORIOS, Maturidade, parse_catalogo
from tests.unit.domain.comercial.conftest import REAL, variante

ROOT = Path(__file__).resolve().parents[4]
CAPACIDADES = (ROOT / "marketing" / "CAPACIDADES.md").read_text(encoding="utf-8")


def _ids(novos: list[str], maturidade: str = "ativo_agora") -> str:
    def mutar(d: dict[str, Any]) -> None:
        d["capacidades_ativas"][0].update(capacidade_ids=novos, maturidade=maturidade)

    return variante(mutar)


def _com_texto(extra: str) -> str:
    def mutar(d: dict[str, Any]) -> None:
        item = d["nao_fazemos"][2]
        item["resposta"] = f"{extra} {item['resposta']}"

    return variante(mutar)


def test_catalogo_real_bate_com_capacidades() -> None:
    assert problemas_do_vinculo(parse_catalogo(REAL), CAPACIDADES) == []


def test_matriz_lida_com_status() -> None:
    matriz = ler_matriz(CAPACIDADES)
    assert {"C01", "C20", "C21", "C44", "C45", "C50"} <= set(matriz)
    assert matriz["C20"].ativa and matriz["C21"].ativa
    assert not matriz["C32"].ativa  # "Disponível no código; confirme o deploy"
    assert not matriz["C43"].ativa
    assert all(m.status.startswith(STATUS_ATIVOS) == m.ativa for m in matriz.values())


def test_maturidade_sustentada_pela_matriz() -> None:
    matriz = ler_matriz(CAPACIDADES)
    assert matriz["C20"].sustenta(Maturidade.ATIVO_AGORA)
    assert matriz["C47"].sustenta(Maturidade.EM_HABILITACAO)  # "Disponível no código"
    assert not matriz["C47"].sustenta(Maturidade.ATIVO_AGORA)
    assert matriz["C50"].sustenta(Maturidade.EM_HABILITACAO)  # código pronto, falta o deploy
    assert not matriz["C50"].sustenta(Maturidade.ATIVO_AGORA)
    assert matriz["C50"].sustenta(Maturidade.FUTURO)


def test_faq_whatsapp_e_test_drive_citam_c20_c21() -> None:
    catalogo = parse_catalogo(REAL)
    faq = {f.chave: f for f in catalogo.faq_sincronizado}
    for chave in ("test_drive", "whatsapp"):
        assert {"C20", "C21"} <= set(faq[chave].capacidade_ids)
    assert "link privado" in faq["test_drive"].resposta
    assert "sem mexer no WhatsApp atual" in faq["test_drive"].resposta
    assert "API oficial da Meta" in faq["test_drive"].resposta


def test_termos_obrigatorios_na_trava() -> None:
    termos = {t.casefold() for t in parse_catalogo(REAL).termos.termos_proibidos_saida}
    assert termos >= TERMOS_OBRIGATORIOS
    assert {"1,3%", "69s"} <= termos  # números sem auditoria nunca saem


def test_fontes_auditadas_so_os_dois_dados_verificados() -> None:
    fontes = parse_catalogo(REAL).fontes_auditadas
    assert sorted(f.percentual for f in fontes) == [52, 54]
    assert "fora do horário" in fontes[0].frase and "fora do horário" in fontes[1].frase
    assert all(f.url_auditoria_interna.startswith("https://") for f in fontes)


# --- Negativos: a conferência quebra o CI -----------------------------------------------------


def test_id_inexistente_quebra() -> None:
    problemas = problemas_do_vinculo(parse_catalogo(_ids(["C99"])), CAPACIDADES)
    assert any("C99: ID inexistente" in p for p in problemas)


def test_capacidade_nao_ativa_marcada_como_ativa_quebra() -> None:
    problemas = problemas_do_vinculo(parse_catalogo(_ids(["C32"])), CAPACIDADES)
    assert any(p.startswith("C32: maturidade ativo_agora sem lastro") for p in problemas)


def test_kit_vendido_como_ativo_antes_do_deploy_quebra() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["kit_fisico_politica"]["maturidade"] = "ativo_agora"

    problemas = problemas_do_vinculo(parse_catalogo(variante(mutar)), CAPACIDADES)
    assert any(p.startswith("C50: maturidade ativo_agora sem lastro") for p in problemas)


def test_planejado_vendido_como_em_habilitacao_quebra() -> None:
    planejado = CAPACIDADES.replace(
        "Disponível no código; depende do deploy da migração 0032",
        "Planejado; depende do deploy da migração 0032",
    )
    problemas = problemas_do_vinculo(parse_catalogo(REAL), planejado)
    assert any(p.startswith("C50: maturidade em_habilitacao sem lastro") for p in problemas)


def test_em_habilitacao_com_codigo_pronto_passa() -> None:
    assert problemas_do_vinculo(parse_catalogo(_ids(["C47"], "em_habilitacao")), CAPACIDADES) == []


def test_capacidade_marcada_nao_implementada_na_matriz_quebra() -> None:
    matriz = CAPACIDADES.replace(
        "(D117: também em implantação com planilha aprovada) | Disponível agora |",
        "(D117: também em implantação com planilha aprovada) | Não implementado |",
    )
    assert matriz != CAPACIDADES
    problemas = problemas_do_vinculo(parse_catalogo(REAL), matriz)
    assert any(p.startswith("C20: maturidade ativo_agora sem lastro") for p in problemas)


@pytest.mark.parametrize(
    "termo",
    ["garantia 100%", "blindagem", "imune", "zero risco", "à prova de falhas", "Zero Risco"],
)
def test_termo_proibido_no_texto_quebra(termo: str) -> None:
    problemas = problemas_do_vinculo(
        parse_catalogo(_com_texto(f"Atendimento {termo}.")), CAPACIDADES
    )
    assert any("termo proibido" in p for p in problemas)


@pytest.mark.parametrize("termo", ["1,3%", "69s", "entrega grátis garantida"])
def test_numero_sem_auditoria_ou_frete_prometido_quebra(termo: str) -> None:
    problemas = problemas_do_vinculo(parse_catalogo(_com_texto(f"Temos {termo}.")), CAPACIDADES)
    assert any("termo proibido" in p for p in problemas)


@pytest.mark.parametrize("termo", TERMOS_PORTAO_3[:4])
def test_termo_do_portao_3_quebra(termo: str) -> None:
    problemas = problemas_do_vinculo(parse_catalogo(_com_texto(f"Temos {termo}.")), CAPACIDADES)
    assert any(repr(termo) in p for p in problemas)


def test_termo_obrigatorio_removido_da_trava_quebra_a_carga() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["termos"]["termos_proibidos_saida"].remove("blindagem")

    with pytest.raises(ValueError, match="blindagem"):
        parse_catalogo(variante(mutar))


def test_termo_de_tom_fora_da_trava_quebra() -> None:
    def mutar(d: dict[str, Any]) -> None:
        d["termos"]["termos_proibidos_saida"].remove("sem erro")

    problemas = problemas_do_vinculo(parse_catalogo(variante(mutar)), CAPACIDADES)
    assert any("'sem erro' não é barrado" in p for p in problemas)


def test_id_fora_do_formato_quebra_a_carga() -> None:
    with pytest.raises(ValueError, match="formato Cnn"):
        parse_catalogo(_ids(["X1"]))
