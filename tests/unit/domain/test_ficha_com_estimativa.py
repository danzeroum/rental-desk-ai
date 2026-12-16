"""D112: a ficha pedida de um imóvel já cotado repete a mesma estimativa (imob-c14)."""

from __future__ import annotations

from tests.golden.bateria_imobiliaria import CENARIOS, Cenario, run_cenario, shown_estimates
from tests.golden.bateria_imobiliaria import V as Volta

BUSCA = "Quero uma casa para 6 pessoas de 10/12 a 15/12"


async def _ficha(*voltas: str) -> tuple[dict[str, str], str]:
    cenario = Cenario("ficha", "ficha", "ficha", tuple(Volta(t) for t in (BUSCA, *voltas)))
    relatorio = await run_cenario(cenario)
    lista = shown_estimates(relatorio.voltas[0].resposta)
    return lista, relatorio.voltas[-1].resposta


async def test_ficha_pelo_codigo_repete_a_estimativa_da_lista() -> None:
    lista, ficha = await _ficha("Me fala mais da CASA03")
    assert shown_estimates(ficha) == {"CASA03": lista["CASA03"]}
    assert "o valor depende das datas" not in ficha


async def test_ficha_pela_posicao_repete_a_estimativa_da_lista() -> None:
    lista, ficha = await _ficha("Me fala mais da segunda")
    assert shown_estimates(ficha) == {"CASA03": lista["CASA03"]}


async def test_ficha_sem_datas_nao_inventa_valor() -> None:
    cenario = Cenario("sem-datas", "sem datas", "ficha", (Volta("Me fala mais da CASA03"),))
    ficha = (await run_cenario(cenario)).voltas[-1].resposta
    assert "Estimativa" not in ficha
    assert "R$" not in ficha


def test_cenario_da_bateria_confere_a_mesma_estimativa() -> None:
    c14 = next(c for c in CENARIOS if c.id == "imob-c14")
    assert c14.voltas[1].espera.mesma_estimativa
