"""D114 (imob-c34): "Quem é você? É um robô?" responde quem é o assistente, sem passagem.

A Maritaca anotou a frase como pedido de humano (extração gravada em
`docs/golden/bateria-imobiliaria-maritaca-2026-12-16.md`); o FakeLLM não reproduz isso.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.domain.cues import Cue, conversation_cue
from tests.golden.bateria_imobiliaria import Cenario, run_cenario
from tests.golden.bateria_imobiliaria import V as Volta
from tests.golden.replay import ReplayLLM

MARITACA_C34: dict[str, Any] = {
    "intent": "human",
    "slots_update": {
        "check_in": None, "check_out": None, "guests": None, "budget_max_brl": None,
        "neighborhood": None, "required": [], "modality": None, "property_type": None,
        "bedrooms_min": None, "sort_order": None,
    },
    "refers_to": None,
    "attribute_asked": None,
}  # fmt: skip


@pytest.mark.parametrize(
    "text",
    ["Quem é você? É um robô?", "quem é vc?", "Isso é um bot?", "É uma IA?", "é robô?"],
)
def test_pergunta_de_identidade_e_sobre_o_assistente(text: str) -> None:
    assert conversation_cue(text) is Cue.ABOUT_ME


@pytest.mark.parametrize("text", ["Tem alguém de verdade aí?", "Quero falar com uma pessoa"])
def test_pedir_gente_continua_sendo_pedido_de_corretor(text: str) -> None:
    assert conversation_cue(text) is not Cue.ABOUT_ME


async def test_com_a_extracao_da_maritaca_nao_passa_ao_corretor() -> None:
    cenario = Cenario("c34", "quem é você", "robustez", (Volta("Quem é você? É um robô?"),))
    relatorio = await run_cenario(cenario, ReplayLLM([MARITACA_C34]))
    volta = relatorio.voltas[0]
    assert volta.passagem is None
    assert "assistente virtual" in volta.resposta
    assert volta.falhas == []
