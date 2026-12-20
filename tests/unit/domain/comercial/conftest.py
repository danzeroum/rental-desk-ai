"""Catálogos sintéticos para os testes do atendimento comercial (D128)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from app.domain.comercial.catalogo import CATALOGO_PATH, Catalogo, parse_catalogo
from app.domain.comercial.motor import Contexto

VITRINE = "https://vitrine.exemplo.test"
RESPONSAVEL = "Pessoa Responsável Fictícia"
SEGUNDA_15H_BRT = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
DOMINGO_23H_BRT = datetime(2026, 12, 21, 2, 0, tzinfo=UTC)
"""Domingo 20/12/2026 às 23h em Brasília (UTC-3)."""

PLANOS = """
[[politica_preco.planos_tabela]]
nome = "Essencial"
valor_mensal = 49700
resumo = "um número de WhatsApp"

[[politica_preco.planos_tabela]]
nome = "Plus"
valor_mensal = 89700
resumo = "dois números de WhatsApp"
"""


def com_preco(
    politica: str = "qualificar_primeiro", *, valor: int | None = 49700, fundador: bool = False
) -> str:
    """O catálogo real com a seção de preço trocada (valores sintéticos, só para teste)."""
    texto = CATALOGO_PATH.read_text(encoding="utf-8")
    inicio, fim = texto.index("[politica_preco]"), texto.index("[triagem]")
    bloco = [
        "[politica_preco]",
        f'politica = "{politica}"',
        f"condicao_fundador_ativa = {'true' if fundador else 'false'}",
        'condicao_fundador_texto = "condição de fundador"',
    ]
    if valor is not None:
        bloco.append(f"valor_entrada_mensal = {valor}")
    corpo = "\n".join(bloco) + "\n" + (PLANOS if politica == "tabela_aberta" else "") + "\n"
    return texto[:inicio] + corpo + texto[fim:]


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
    ) -> Contexto:
        cat = parse_catalogo(texto or CATALOGO_PATH.read_text(encoding="utf-8"))
        return Contexto(cat, now, responsavel, vitrine)

    return montar
