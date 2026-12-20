"""Catálogos sintéticos para os testes do atendimento comercial (D130)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
import yaml

from app.domain.comercial.catalogo import CATALOGO_PATH, Catalogo, parse_catalogo
from app.domain.comercial.motor import Contexto

VITRINE = "https://vitrine.exemplo.test"
RESPONSAVEL = "Pessoa Responsável Fictícia"
SEGUNDA_15H_BRT = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
DOMINGO_23H_BRT = datetime(2026, 12, 21, 2, 0, tzinfo=UTC)
"""Domingo 20/12/2026 às 23h em Brasília (UTC-3)."""

REAL = CATALOGO_PATH.read_text(encoding="utf-8")
PLANOS: list[dict[str, Any]] = [
    {"tier": "basico", "nome": "Básico", "valor_mensal": 49700, "resumo": "um número"},
    {"tier": "carro_chefe", "nome": "Carro-Chefe", "valor_mensal": 89700, "resumo": "com kit"},
    {"tier": "escala", "nome": "Escala", "valor_mensal": 149700, "resumo": "kit maior"},
]
"""Valores sintéticos, só para teste (o catálogo real não traz preço: pendência humana)."""


def dados_reais() -> dict[str, Any]:
    dados: dict[str, Any] = yaml.safe_load(REAL)
    return dados


def variante(mutar: Callable[[dict[str, Any]], object]) -> str:
    """O catálogo real com uma mudança aplicada no mapa, de volta em YAML."""
    dados = dados_reais()
    mutar(dados)
    return yaml.safe_dump(dados, allow_unicode=True, sort_keys=False)


def com_preco(
    politica: str = "qualificar_primeiro",
    *,
    valor: int | None = 49700,
    fundador: bool = False,
    planos: bool | None = None,
    kit: str | None = None,
) -> str:
    """O catálogo real com a seção de preço trocada (valores sintéticos, só para teste)."""

    def mutar(d: dict[str, Any]) -> None:
        preco = {
            "politica": politica,
            "condicao_fundador_ativa": fundador,
            "condicao_fundador_texto": "condição de fundador",
            "planos_tabela": PLANOS if (politica == "tabela_aberta" or planos) else [],
        }
        if valor is not None:
            preco["valor_entrada_mensal"] = valor
        d["politica_preco"] = preco
        if kit is not None:
            d["kit_fisico_politica"]["maturidade"] = kit
            for item in d["faq_sincronizado"]:
                if item["chave"] == "kit_fisico":
                    item["maturidade"] = kit

    return variante(mutar)


@pytest.fixture
def catalogo() -> Catalogo:
    return parse_catalogo(CATALOGO_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def ctx(catalogo: Catalogo) -> Contexto:
    return Contexto(catalogo, SEGUNDA_15H_BRT, RESPONSAVEL, VITRINE)


@pytest.fixture
def contexto() -> Callable[..., Contexto]:
    def montar(
        texto: str | None = None,
        *,
        now: datetime = SEGUNDA_15H_BRT,
        responsavel: str | None = RESPONSAVEL,
        vitrine: str | None = VITRINE,
        cobranca: bool = False,
    ) -> Contexto:
        cat = parse_catalogo(texto or CATALOGO_PATH.read_text(encoding="utf-8"))
        return Contexto(cat, now, responsavel, vitrine, cobranca_ativa=cobranca)

    return montar
