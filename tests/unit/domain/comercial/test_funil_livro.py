"""Janela de 24 h, prioridade e funil da caixa de Interessados; linha anônima do livro (D130)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.comercial.funil import (
    FichaResumo,
    filtro,
    funil,
    janela,
    ordenar,
    urgente,
)
from app.domain.comercial.livro import CHAVES, HANDOFF_COMERCIAL, registro_comercial
from app.domain.comercial.motor import Evento
from app.domain.comercial.regras_dmn import MotivoTrava, Regra
from app.domain.decision_ledger import ValidatorOutcome

NOW = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)


def _ficha(status: str, *, inbound_h: float | None, criada_h: float = 1.0) -> FichaResumo:
    inbound = NOW - timedelta(hours=inbound_h) if inbound_h is not None else None
    return FichaResumo(status, NOW - timedelta(hours=criada_h), inbound, False, False)


def test_janela_conta_o_que_falta() -> None:
    j = janela(NOW - timedelta(hours=9, minutes=28), NOW)
    assert j.aberta and j.rotulo == "Janela fecha em 14h32"


def test_janela_fechada_e_sem_mensagem() -> None:
    assert janela(NOW - timedelta(hours=24), NOW).rotulo == "Janela de 24 h fechada"
    assert janela(NOW - timedelta(hours=24, seconds=-60), NOW).aberta  # 1 min antes de fechar
    assert janela(None, NOW).rotulo == "Sem mensagem do cliente"


@pytest.mark.parametrize(
    ("status", "horas", "esperado"),
    [
        ("pendente", 22.5, True),  # 1h30 de janela
        ("em_atendimento", 22.01, True),
        ("pendente", 22.0, False),  # exatamente 2 h: ainda não
        ("fechado", 23.0, False),  # fechado nunca é urgente
        ("pendente", 25.0, False),  # janela já fechou
    ],
)
def test_urgente_abaixo_de_duas_horas(status: str, horas: float, esperado: bool) -> None:
    assert urgente(status, janela(NOW - timedelta(hours=horas), NOW)) is esperado


def test_ordem_urgentes_primeiro_depois_mais_novas() -> None:
    itens = [
        (_ficha("pendente", inbound_h=1, criada_h=5), "antiga"),
        (_ficha("pendente", inbound_h=23.5), "urgente-30min"),
        (_ficha("pendente", inbound_h=1, criada_h=1), "nova"),
        (_ficha("pendente", inbound_h=22.5), "urgente-1h30"),
    ]
    assert [x for _, x in ordenar(itens, NOW)] == [
        "urgente-30min",
        "urgente-1h30",
        "nova",
        "antiga",
    ]


def test_funil_de_quatro_numeros() -> None:
    fichas = [
        FichaResumo("pendente", NOW, None, True, False),
        FichaResumo("test_drive", NOW, None, True, True),
        FichaResumo("fechado", NOW, None, False, False),
        FichaResumo("encerrado", NOW, None, False, False),  # encerrado não é fechamento
    ]
    f = funil(fichas)
    assert (f.conversas_novas, f.triagem_completa, f.test_drives, f.fechamentos) == (4, 2, 1, 1)
    assert f.triagem_percentual == 50
    assert funil([]).triagem_percentual == 0


def test_filtro_desconhecido_cai_no_padrao() -> None:
    assert filtro("x") == "pendentes" and filtro("fechados") == "fechados"


@pytest.mark.parametrize("evento", list(Evento))
def test_livro_so_tem_chaves_fechadas(evento: Evento) -> None:
    r = registro_comercial(
        correlation_id="c", evento=evento, regra=Regra.TAKEOVER, fora_horario=True,
        takeover=True, trava=(MotivoTrava(next(iter(MotivoTrava)).value),),
    )  # fmt: skip
    assert set(r.elevated_details or {}) == CHAVES
    assert r.intent == evento.value.lower() and r.elevated_event
    assert r.property_codes == () and r.llm_model is None and r.catalog_hash is None
    assert r.validator_outcome is ValidatorOutcome.FALLBACK
    assert r.handoff_reason == HANDOFF_COMERCIAL


def test_eventos_exigidos_pelo_ciclo() -> None:
    nomes = {e.value for e in Evento}
    for exigido in (
        "COMERCIAL_DUVIDA", "COMERCIAL_CONTRA_PROPOSTA", "COMERCIAL_FORA_ESCOPO",
        "COMERCIAL_COMPRADOR_FINAL", "COMERCIAL_TAKEOVER_HUMANO", "COMERCIAL_PASSAGEM",
        "COMERCIAL_RETOMADA_AUTO", "COMERCIAL_CHECKOUT_GERADO", "COMERCIAL_PAGAMENTO_CONFIRMADO",
        "COMERCIAL_CORREIOS_ATUALIZADO", "KIT_FISICO_PEDIDO_CRIADO", "KIT_FISICO_LOTE_GERADO",
    ):  # fmt: skip
        assert exigido in nomes, exigido


def test_livro_sem_trava_nem_passagem() -> None:
    r = registro_comercial(
        correlation_id="c", evento=Evento.DUVIDA, regra=Regra.C02, fora_horario=False
    )
    assert r.validator_outcome is ValidatorOutcome.SKIPPED and r.handoff_reason is None
    assert (r.elevated_details or {})["fora_horario"] is False
