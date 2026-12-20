"""Portão anti-vaporware (D128): `catalogo_comercial.toml ↔ marketing/CAPACIDADES.md`.

Quebra o CI se o catálogo comercial citar ID inexistente, capacidade não ativa ou termo
proibido. Os testes negativos provam que a conferência pega cada tipo de erro.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.comercial.capacidades import (
    STATUS_ATIVOS,
    TERMOS_PORTAO_3,
    ler_matriz,
    problemas_do_vinculo,
)
from app.domain.comercial.catalogo import (
    CATALOGO_PATH,
    TERMOS_OBRIGATORIOS,
    parse_catalogo,
)

ROOT = Path(__file__).resolve().parents[4]
CAPACIDADES = (ROOT / "marketing" / "CAPACIDADES.md").read_text(encoding="utf-8")
REAL = CATALOGO_PATH.read_text(encoding="utf-8")
IDS_COMO_FUNCIONA = 'capacidade_ids = ["C01", "C02", "C03", "C08"]'


def _trocar_ids(novo: str) -> str:
    errado = REAL.replace(IDS_COMO_FUNCIONA, f"capacidade_ids = {novo}", 1)
    assert errado != REAL
    return errado


def test_catalogo_real_bate_com_capacidades() -> None:
    assert problemas_do_vinculo(parse_catalogo(REAL), CAPACIDADES) == []


def test_matriz_lida_com_status() -> None:
    matriz = ler_matriz(CAPACIDADES)
    assert {"C01", "C20", "C21", "C44", "C45"} <= set(matriz)
    assert matriz["C20"].ativa and matriz["C21"].ativa
    assert not matriz["C32"].ativa  # "Disponível no código; confirme o deploy"
    assert not matriz["C43"].ativa
    assert all(m.status.startswith(STATUS_ATIVOS) == m.ativa for m in matriz.values())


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


def test_fontes_auditadas_so_os_dois_dados_verificados() -> None:
    fontes = parse_catalogo(REAL).fontes_auditadas
    assert sorted(f.percentual for f in fontes) == [52, 54]
    assert all(f.url_auditoria_interna.startswith("https://") for f in fontes)


# --- Negativos: a conferência quebra o CI -----------------------------------------------------


def test_id_inexistente_quebra() -> None:
    errado = REAL.replace(
        'capacidade_ids = ["C01", "C02", "C03", "C08"]', 'capacidade_ids = ["C99"]', 1
    )
    assert errado != REAL
    problemas = problemas_do_vinculo(parse_catalogo(errado), CAPACIDADES)
    assert any("C99: ID inexistente" in p for p in problemas)


def test_capacidade_nao_ativa_quebra() -> None:
    errado = REAL.replace(
        'capacidade_ids = ["C01", "C02", "C03", "C08"]', 'capacidade_ids = ["C32"]', 1
    )
    problemas = problemas_do_vinculo(parse_catalogo(errado), CAPACIDADES)
    assert any("C32: capacidade não ativa" in p for p in problemas)


def test_capacidade_marcada_nao_implementada_na_matriz_quebra() -> None:
    matriz = CAPACIDADES.replace(
        "| C20 | Test-drive por link privado", "| C20 | Test-drive por link privado [PLANEJADO]"
    ).replace(
        "(D117: também em implantação com planilha aprovada) | Disponível agora |",
        "(D117: também em implantação com planilha aprovada) | Não implementado |",
    )
    assert matriz != CAPACIDADES
    problemas = problemas_do_vinculo(parse_catalogo(REAL), matriz)
    assert any(p.startswith("C20: capacidade não ativa") for p in problemas)


@pytest.mark.parametrize(
    "termo",
    ["garantia 100%", "blindagem", "imune", "zero risco", "à prova de falhas", "Zero Risco"],
)
def test_termo_proibido_no_texto_quebra(termo: str) -> None:
    errado = REAL.replace(
        "Não fazemos follow-up ativo", f"Atendimento com {termo}. Não fazemos follow-up ativo", 1
    )
    problemas = problemas_do_vinculo(parse_catalogo(errado), CAPACIDADES)
    assert any("termo proibido" in p for p in problemas)


@pytest.mark.parametrize("termo", TERMOS_PORTAO_3[:4])
def test_termo_do_portao_3_quebra(termo: str) -> None:
    errado = REAL.replace("Não fazemos follow-up ativo", f"Temos {termo}. Não fazemos follow-up", 1)
    problemas = problemas_do_vinculo(parse_catalogo(errado), CAPACIDADES)
    assert any(repr(termo) in p for p in problemas)


def test_termo_obrigatorio_removido_da_trava_quebra_a_carga() -> None:
    errado = REAL.replace('  "blindagem",\n', "", 1)
    assert errado != REAL
    with pytest.raises(ValueError, match="blindagem"):
        parse_catalogo(errado)


def test_termo_de_tom_fora_da_trava_quebra() -> None:
    errado = REAL.replace('  "sem erro",\n', "", 1)
    problemas = problemas_do_vinculo(parse_catalogo(errado), CAPACIDADES)
    assert any("'sem erro' não é barrado" in p for p in problemas)


def test_id_fora_do_formato_quebra_a_carga() -> None:
    errado = REAL.replace(
        'capacidade_ids = ["C01", "C02", "C03", "C08"]', 'capacidade_ids = ["X1"]', 1
    )
    with pytest.raises(ValueError, match="formato Cnn"):
        parse_catalogo(errado)
