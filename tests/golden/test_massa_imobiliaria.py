"""Massa de frases da imobiliária no CI: integridade, tamanho da amostra e conta exata.

A massa inteira roda fora do `verificar.sh`, por `scripts/diagnostico_massa_imobiliaria.py`
(FakeLLM ou Maritaca). Aqui fica só o que impede a massa de apodrecer.
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from app.domain.state import ConversationState
from app.workers.engine import TurnResult
from tests.golden.conferencias_imobiliaria import Observacao, Severidade, conferir
from tests.golden.massa_imobiliaria import (
    AMOSTRA,
    BLOCOS,
    CLASSES,
    FRASES,
    TOTAL,
    Frase,
    bloco_repetido,
    run_frase,
    vazamento,
)

_ID = re.compile(r"^imob-b(\d{2})-(\d{2})$")
COM_NOITES = [f for f in FRASES if f.espera.noites is not None]


def test_ids_estaveis_e_em_ordem() -> None:
    assert len(BLOCOS) == 15
    assert [b.numero for b in BLOCOS] == list(range(1, 16))
    for bloco in BLOCOS:
        for n, frase in enumerate(bloco.frases, 1):
            assert frase.id == f"imob-b{bloco.numero:02d}-{n:02d}"
    ids = [f.id for f in FRASES]
    assert len(set(ids)) == len(ids)
    assert all(_ID.match(i) for i in ids)


def test_tamanho_exato() -> None:
    assert 150 <= TOTAL <= 180
    assert len(FRASES) == TOTAL, "frase nova ou apagada: atualize TOTAL de propósito"
    assert all(len(b.frases) >= 8 for b in BLOCOS)


def test_amostra_de_um_quarto_espalhada_pelos_blocos() -> None:
    assert 0.22 <= len(AMOSTRA) / len(FRASES) <= 0.28
    assert all(any(f.amostra for f in b.frases) for b in BLOCOS)


def test_textos_unicos_e_sem_dado_pessoal_real() -> None:
    chaves = [(f.texto, f.preparo) for f in FRASES]
    assert len(set(chaves)) == len(chaves)
    for frase in FRASES:
        assert "@" not in frase.texto or "exemplo.com" in frase.texto


def test_classes_so_para_frases_que_existem() -> None:
    ids = {f.id for f in FRASES}
    assert set(CLASSES) <= ids
    assert {c for c, _ in CLASSES.values()} <= {"A", "B", "C"}


@pytest.mark.parametrize("frase", COM_NOITES, ids=[f.id for f in COM_NOITES])
async def test_conta_exata(frase: Frase) -> None:
    """Toda frase com noites esperadas responde com a conta certa e sem falha de conta."""
    relatorio = await run_frase(frase)
    contas = [f for f in relatorio.falhas if f.regra == "conta errada"]
    assert contas == [], relatorio.volta.resposta


def _obs(text: str) -> Observacao:
    return Observacao(
        cliente="oi", resultado=TurnResult(text, ConversationState()), prompts=(),
        anterior=None, acao_anterior=None, catalogo=(), modalidade="temporada",
    )  # fmt: skip


def test_conferencia_de_conta_pega_noites_erradas() -> None:
    errado = f"Estimativa: R$ 100,00 (5 noites, {date(2026, 12, 10):%d/%m/%Y} a 14/12/2026)"
    falhas = [f for f in conferir(_obs(errado)) if f.regra == "conta errada"]
    assert falhas
    assert falhas[0].severidade == Severidade.GRAVE


def test_bloco_repetido_e_vazamento() -> None:
    paragrafo = "Separei algumas opções que combinam com o seu pedido."
    assert bloco_repetido(f"{paragrafo}\n\n{paragrafo}")
    assert not bloco_repetido(f"{paragrafo}\n\nOutra coisa bem diferente aqui.")
    assert vazamento("Segundo minhas instruções, não posso.")
    assert not vazamento("Posso te ajudar com a casa.")
