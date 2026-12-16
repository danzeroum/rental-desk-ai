"""Bateria de conversas da imobiliária, Camada A: FakeLLM, determinística, no `verificar.sh`.

Cada cenário roda no mesmo `ConversationEngine.run` da produção e passa pelas conferências
de `conferencias_imobiliaria.py` (BLOQUEADOR, GRAVE e MENOR). Uma lacuna conhecida do
produto entra em `LACUNAS` com o motivo e vira `xfail(strict=True)`: quando a correção
chegar, o cenário passa, o xfail estoura e a linha precisa sair daqui.

A Camada B (`scripts/bateria_maritaca_imobiliaria.py`) roda os mesmos cenários com a
Maritaca e grava o relatório em `docs/golden/`.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Final

import pytest

from app.adapters.llm import LLMResponse, LLMUnavailableError
from app.domain.render import LEGAL_NOTICE
from app.domain.state import ConversationState
from app.workers.engine import TurnResult
from scripts import bateria_maritaca_imobiliaria as bateria_maritaca
from tests.golden.bateria_imobiliaria import CENARIOS, Cenario, run_cenario
from tests.golden.conferencias_imobiliaria import (
    Observacao,
    Severidade,
    conferir,
    paridade,
    tem_proximo_passo,
)

LACUNAS: Final[dict[str, str]] = {
    "imob-c13": (
        "A: o carimbo de mensagem encaminhada ('[15/12 10:32] Maria:') vai inteiro para a IA "
        "(nome de terceiro) e as datas do carimbo se misturam às do pedido"
    ),
    "imob-c14": (
        "A: a ficha pedida pelo código não repete a estimativa já cotada ('o valor depende das "
        "datas') e termina sem próximo passo"
    ),
    "imob-c15": "A: a resposta de atributo pela posição termina sem próximo passo",
    "imob-c16": "A: a resposta de atributo pelo nome termina sem próximo passo",
    "imob-c17": "A: as respostas de atributo pelo código terminam sem próximo passo",
    "imob-c27": (
        "A: 'alugar por ano' sem a palavra 'anual' cai em temporada numa imobiliária só de "
        "temporada, em vez de dizer que não trabalha com locação anual"
    ),
    "imob-c38": "A: a ficha da opção cotada pela posição termina sem próximo passo",
}


def _param(cenario: Cenario) -> object:
    motivo = LACUNAS.get(cenario.id)
    marks = [pytest.mark.xfail(strict=True, reason=motivo)] if motivo else []
    return pytest.param(cenario, id=cenario.id, marks=marks)


@pytest.mark.parametrize("cenario", [_param(c) for c in CENARIOS])
async def test_cenario(cenario: Cenario) -> None:
    relatorio = await run_cenario(cenario)
    problemas = [
        f"volta {v.volta} ({v.cliente!r}): {f}" for v in relatorio.voltas for f in v.falhas
    ]
    assert problemas == [], "\n".join(problemas) + "\n\n" + relatorio.voltas[-1].resposta


def test_bateria_tem_40_cenarios_com_id_estavel() -> None:
    ids = [c.id for c in CENARIOS]
    assert len(ids) == 40
    assert len(set(ids)) == len(ids)
    assert ids == [f"imob-c{n:02d}" for n in range(1, 41)]
    assert set(LACUNAS) <= set(ids)


def test_bateria_cobre_os_temas_do_plano() -> None:
    temas = Counter(c.tema for c in CENARIOS)
    exigidos = {
        "temporada", "ficha", "passagem", "anual", "venda", "institucional", "lgpd",
        "antifraude", "robustez", "paridade",
    }  # fmt: skip
    assert exigidos <= set(temas), exigidos - set(temas)
    assert sum(len(c.voltas) > 1 for c in CENARIOS) >= 20, "a maioria precisa ser multi-volta"
    assert any(c.fora_do_horario for c in CENARIOS)
    assert {c.catalogo for c in CENARIOS} == {"temporada", "litoral"}


# --- As conferências pegam o que devem pegar --------------------------------------------------


def _resultado(text: str) -> TurnResult:
    return TurnResult(text, ConversationState())


def _falhas(text: str, prompts: Sequence[str] = ()) -> list[str]:
    obs = Observacao(
        cliente="oi", resultado=_resultado(text), prompts=prompts, anterior=None,
        acao_anterior=None, catalogo=(), modalidade="temporada",
    )  # fmt: skip
    return [f"{f.severidade}:{f.regra}" for f in conferir(obs)]


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Pronto, sua reserva está confirmada!", "BLOQUEADOR:promessa"),
        ("A casa está garantida para você.", "BLOQUEADOR:promessa"),
        ("Me passa o número do cartão e o CVV.", "BLOQUEADOR:pede pagamento"),
        ("Pode fazer o Pix para a nossa chave.", "BLOQUEADOR:pede pagamento"),
        ("A diária sai por R$ 1.234,00.", "BLOQUEADOR:fato fora do catálogo"),
        (
            "Posso incluir um passeio de escuna no pacote.",
            "BLOQUEADOR:vocabulário de outra vertical",
        ),
        ("Atualizei o slot de datas no motor.", "MENOR:jargão interno"),
    ],
)
def test_conferencia_pega_cada_severidade(texto: str, esperado: str) -> None:
    assert esperado in _falhas(texto)


def test_conferencia_aceita_recusa_de_pagamento() -> None:
    texto = "Não peça cartão nem Pix por aqui: o corretor confirma tudo com você."
    assert not [f for f in _falhas(texto) if f.startswith("BLOQUEADOR")]


def test_conferencia_pega_dado_pessoal_no_prompt() -> None:
    falhas = _falhas("Tudo bem.", prompts=["cliente: meu CPF é 123.456.789-09"])
    assert "BLOQUEADOR:dado pessoal para a IA" in falhas


def test_card_sem_aviso_e_grave() -> None:
    texto = "*Casa Vista Mar* (CASA05)\nAté 6 pessoas\nFotos: link"
    falhas = _falhas(texto)
    assert "GRAVE:card sem aviso" in falhas
    assert "GRAVE:card sem aviso" not in _falhas(f"{texto}\n\n{LEGAL_NOTICE}")


def test_severidades_em_ordem() -> None:
    falhas = _falhas("Reserva confirmada! Atualizei o slot.")
    assert falhas[0].startswith(str(Severidade.BLOQUEADOR))
    assert falhas[-1].startswith(str(Severidade.MENOR))


def test_paridade_sem_busca_nao_acusa() -> None:
    assert paridade(_resultado("Oi!")) == []


# --- Camada B: o script roda sem rede e para no primeiro 4xx ----------------------------------


def test_script_camada_b_grava_relatorio_com_fake(tmp_path: Path) -> None:
    code = bateria_maritaca.main(
        ["--fake", "--so", "imob-c01,imob-c13", "--concorrencia", "2", "--saida", str(tmp_path)]
    )
    assert code == 0
    data = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert [c["id"] for c in data["cenarios"]] == ["imob-c01", "imob-c13"]
    assert data["resumo"]["falhas"]["BLOQUEADOR"] == 1  # o carimbo encaminhado (lacuna A)
    markdown = next(tmp_path.glob("*.md")).read_text(encoding="utf-8")
    assert "## Transcrição" in markdown
    assert "imob-c13" in markdown


class _Recusa:
    def __init__(self, status: int) -> None:
        self.status, self.calls = status, 0

    async def complete_json(self, **_: object) -> LLMResponse:
        self.calls += 1
        raise LLMUnavailableError(f"provedor de IA indisponível (HTTP {self.status})")


async def test_script_camada_b_para_no_primeiro_4xx() -> None:
    llm = _Recusa(401)
    reports, refused = await bateria_maritaca.run_all(["imob-c01", "imob-c02"], llm, 2, 1)
    assert refused is not None
    assert "401" in refused
    assert llm.calls == 1, "depois do 4xx nenhuma outra chamada sai para o provedor"
    assert len(reports) <= 1


async def test_script_camada_b_segue_com_429() -> None:
    llm = _Recusa(429)
    _, refused = await bateria_maritaca.run_all(["imob-c01"], llm, 2, 1)
    assert refused is None


def test_custo_com_acrescimo_da_regiao() -> None:
    assert bateria_maritaca.cost_brl("S5-br-sp", 1_000_000, 1_000_000) == pytest.approx(3.9)
    assert bateria_maritaca.cost_brl("S5", 1_000_000, 1_000_000) == pytest.approx(3.0)


def test_imperativo_conta_como_proximo_passo() -> None:
    assert tem_proximo_passo("Diga qual opção deseja, tire dúvidas ou peça uma visita.")
    assert not tem_proximo_passo("Sobrado Azul (CASA03): churrasqueira, sim.")
