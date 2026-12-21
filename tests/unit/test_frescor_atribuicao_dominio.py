"""Domínio puro do PR-B (D136): comando de frescor, contrato de atribuição, trava de linha
compartilhada e resumo semanal de 4 linhas. Sem banco, sem rede, sem LLM."""

from __future__ import annotations

import importlib.util
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from app.core import webhook_hmac
from app.domain import atribuicao, contexto_linha, curadoria, resumo_quarto
from app.domain import frescor_comando as fc
from app.domain.telemetria_qr import EventoQR

AGORA = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"

# ---------------------------------------------------------------- comando de frescor


@pytest.mark.parametrize(
    ("texto", "numero"),
    [
        ("OK HOJE", None), ("ok hoje", None), ("  Ok   Hoje! ", None), ("AGENDA OK", None),
        ("agenda ok.", None), ("AGENDA OK 2", 2), ("ok hoje 12", 12), ("Agênda OK 1", 1),
    ],
)  # fmt: skip
def test_comando_reconhece_so_o_texto_exato(texto: str, numero: int | None) -> None:
    assert fc.parse(texto) == fc.Comando(numero)


@pytest.mark.parametrize(
    "texto",
    ["ok", "hoje ok", "OK HOJE à tarde", "agenda ok amanhã", "AGENDA OK 0", "AGENDA OK 100",
     "AGENDA OK -1", "quero agendar ok hoje", "", "OK HOJE " + "x" * 50],
)  # fmt: skip
def test_comando_recusa_qualquer_outra_frase(texto: str) -> None:
    assert fc.parse(texto) is None


def test_parceiro_sem_numero_confirma_todos_os_vinculos_dele() -> None:
    escolha = fc.escolher(fc.Comando(None), ativos=[1, 2, 3], do_remetente=[3, 1])
    assert escolha == fc.Escolha(fc.Resultado.CONFIRMADO, (1, 3))


def test_parceiro_com_numero_de_outro_parceiro_e_recusado() -> None:
    escolha = fc.escolher(fc.Comando(2), ativos=[1, 2, 3], do_remetente=[3])
    assert escolha == fc.Escolha(fc.Resultado.NUMERO_INVALIDO, (3,))


def test_gestor_com_um_parceiro_dispensa_numero() -> None:
    escolha = fc.escolher(fc.Comando(None), ativos=[4], do_remetente=None)
    assert escolha == fc.Escolha(fc.Resultado.CONFIRMADO, (4,))


def test_gestor_com_varios_parceiros_precisa_do_numero() -> None:
    pedir = fc.escolher(fc.Comando(None), ativos=[2, 1], do_remetente=None)
    assert pedir == fc.Escolha(fc.Resultado.PEDIR_NUMERO, (1, 2))
    assert "válidos: 1, 2" in fc.resposta(pedir)
    certo = fc.escolher(fc.Comando(2), ativos=[2, 1], do_remetente=None)
    assert certo == fc.Escolha(fc.Resultado.CONFIRMADO, (2,))
    errado = fc.escolher(fc.Comando(7), ativos=[2, 1], do_remetente=None)
    assert errado.resultado is fc.Resultado.NUMERO_INVALIDO
    assert fc.resposta(errado).endswith("Números válidos: 1, 2.")


def test_sem_parceiro_ativo_responde_frase_fixa() -> None:
    escolha = fc.escolher(fc.Comando(None), ativos=[], do_remetente=None)
    assert escolha.resultado is fc.Resultado.SEM_PARCEIRO
    assert "painel" in fc.resposta(escolha)


def test_respostas_sao_fixas_e_sem_dado_pessoal() -> None:
    confirmado = fc.resposta(fc.Escolha(fc.Resultado.CONFIRMADO, (1, 3)))
    assert confirmado.startswith("Agenda conferida. Parceiros 1, 3")
    assert "Parceiro 2 " in fc.resposta(fc.Escolha(fc.Resultado.CONFIRMADO, (2,)))


# ---------------------------------------------------------------- contrato de atribuição


def _corpo(**mudancas: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "event_id": "evt_0001-abcd", "placement_id": "0123456789ab", "partner_link_id": "89abcdef",
        "event_type": "partner_claimed", "occurred_at": "2026-12-21T14:59:00Z",
        "trace_id": "trace-0001",
    }  # fmt: skip
    return {**base, **mudancas}


def test_contrato_aceita_o_minimo_e_os_opcionais() -> None:
    evento = atribuicao.AtribuicaoTurismoV1.model_validate(_corpo())
    assert evento.event_type is atribuicao.TipoEvento.PARTNER_CLAIMED
    tenant = uuid.uuid4()
    completo = atribuicao.AtribuicaoTurismoV1.model_validate(
        _corpo(origin_tenant_id=str(tenant), estimated_value_cents=125_050)
    )
    assert completo.origin_tenant_id == tenant
    assert completo.estimated_value_cents == 125_050


@pytest.mark.parametrize(
    "mudanca",
    [
        {"nome": "Maria"},  # extra="forbid": nada de campo a mais (PII não entra)
        {"telefone": "11999998888"},
        {"event_type": "lead_vendido"},
        {"event_id": "curto"},
        {"event_id": "maria@exemplo.com.br"},
        {"trace_id": "+55 11 99999-8888"},
        {"placement_id": "0123456789AB"},
        {"partner_link_id": "89abcdef00"},
        {"occurred_at": "2026-12-21T14:59:00"},  # sem fuso
        {"estimated_value_cents": 10.5},
        {"estimated_value_cents": "1000"},
        {"estimated_value_cents": True},
        {"estimated_value_cents": -1},
        {"estimated_value_cents": atribuicao.VALOR_MAXIMO_CENTS + 1},
        {"estimated_value_brl": "10.00"},
    ],
)
def test_contrato_recusa_campo_extra_formato_livre_e_valor_nao_inteiro(
    mudanca: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        atribuicao.AtribuicaoTurismoV1.model_validate(_corpo(**mudanca))


def test_relogio_adiantado_alem_da_tolerancia() -> None:
    def evento(delta: timedelta) -> atribuicao.AtribuicaoTurismoV1:
        quando = (AGORA + delta).isoformat()
        return atribuicao.AtribuicaoTurismoV1.model_validate(_corpo(occurred_at=quando))

    assert not atribuicao.no_futuro(evento(timedelta(minutes=5)), AGORA)
    assert atribuicao.no_futuro(evento(timedelta(minutes=5, seconds=1)), AGORA)
    assert not atribuicao.no_futuro(evento(-timedelta(days=3)), AGORA)


def test_sla_perdido_soma_e_pausa_no_limite_assumido_zera() -> None:
    estado = atribuicao.EstadoSla(0, pausado=False)
    for _ in range(2):
        estado = atribuicao.sla_apos(atribuicao.TipoEvento.HANDOFF_MISSED, estado, 3)
    assert estado == atribuicao.EstadoSla(2, pausado=False)
    estado = atribuicao.sla_apos(atribuicao.TipoEvento.HANDOFF_MISSED, estado, 3)
    assert estado == atribuicao.EstadoSla(3, pausado=True)
    estado = atribuicao.sla_apos(atribuicao.TipoEvento.PARTNER_CLAIMED, estado, 3)
    assert estado == atribuicao.EstadoSla(0, pausado=True)  # despausar é do gestor
    for tipo in (
        atribuicao.TipoEvento.BOOKING_CONFIRMED,
        atribuicao.TipoEvento.WHATSAPP_HANDOFF_STARTED,
    ):
        assert atribuicao.sla_apos(tipo, estado, 3) == estado


def test_curadoria_usa_a_mesma_regra_de_sla() -> None:
    v = curadoria.Vinculo(
        id=uuid.uuid4(), nome="Passeio", descricao="", condicao="", tags=(), faixa_min_cents=0,
        faixa_max_cents=0, whatsapp="11999998888", active=True, freshness_ok=True,
        last_freshness_at=AGORA, sla_auto_paused=False, missed_handoffs_streak=0,
        sla_miss_threshold=1,
    )  # fmt: skip
    perdido = curadoria.handoff_perdido(v)
    assert (perdido.missed_handoffs_streak, perdido.sla_auto_paused) == (1, True)
    assert curadoria.handoff_assumido(perdido).missed_handoffs_streak == 0


def test_so_assumido_e_reserva_viram_telemetria() -> None:
    assert atribuicao.TELEMETRIA == {
        atribuicao.TipoEvento.PARTNER_CLAIMED: EventoQR.PARTNER_CLAIMED,
        atribuicao.TipoEvento.BOOKING_CONFIRMED: EventoQR.BOOKING_CONFIRMED,
    }


def test_schema_do_contrato_invariantes_em_python_puro() -> None:
    schema = atribuicao.json_schema()
    assert schema["$schema"] == DRAFT_2020_12
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "event_id", "placement_id", "partner_link_id", "event_type", "occurred_at", "trace_id",
    }  # fmt: skip
    tipos = schema["$defs"]["TipoEvento"]["enum"]
    assert tipos == [t.value for t in atribuicao.TipoEvento]
    valor = schema["properties"]["estimated_value_cents"]["anyOf"]
    assert {"type": "null"} in valor
    assert any(v.get("type") == "integer" for v in valor)
    assert "estimated_value_brl" not in schema["properties"]


@pytest.mark.skipif(importlib.util.find_spec("jsonschema") is None, reason="jsonschema ausente")
def test_schema_do_contrato_com_jsonschema() -> None:
    import jsonschema  # type: ignore[import-untyped,unused-ignore]  # noqa: PLC0415

    schema = atribuicao.json_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(_corpo(estimated_value_cents=100), schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(_corpo(nome="x"), schema)


def test_assinatura_hmac_do_emissor() -> None:
    corpo = json.dumps(_corpo()).encode()
    cabecalho = webhook_hmac.assinar("segredo-de-teste", "1766329140", corpo)
    assert cabecalho.startswith("sha256=")
    assert webhook_hmac.assinatura_valida("segredo-de-teste", "1766329140", corpo, cabecalho)
    assert not webhook_hmac.assinatura_valida("outro", "1766329140", corpo, cabecalho)
    assert not webhook_hmac.assinatura_valida("segredo-de-teste", "1766329141", corpo, cabecalho)
    assert not webhook_hmac.assinatura_valida(
        "segredo-de-teste", "1766329140", corpo + b" ", cabecalho
    )
    assert not webhook_hmac.assinatura_valida("", "1766329140", corpo, cabecalho)
    assert not webhook_hmac.assinatura_valida("segredo-de-teste", "1766329140", corpo, None)
    assert webhook_hmac.no_prazo("1000", 1300.0)
    assert not webhook_hmac.no_prazo("1000", 1301.0)
    assert not webhook_hmac.no_prazo("abc", 1000.0)


# ---------------------------------------------------------------- trava de linha compartilhada

ATIVO = contexto_linha.ContextoAtivo(origem="aaaaaaaaaaaa", desde=AGORA - timedelta(hours=2))


def test_sem_contexto_ativo_adota_a_nova_origem() -> None:
    decisao = contexto_linha.decidir(None, "bbbbbbbbbbbb", AGORA)
    assert decisao is contexto_linha.Decisao.ADOTAR
    assert contexto_linha.origem_vigente(None, "bbbbbbbbbbbb", decisao) == "bbbbbbbbbbbb"


def test_contexto_vencido_24h_1min_adota_a_nova() -> None:
    velho = contexto_linha.ContextoAtivo("aaaaaaaaaaaa", AGORA - timedelta(hours=24, minutes=1))
    assert contexto_linha.decidir(velho, "bbbbbbbbbbbb", AGORA) is contexto_linha.Decisao.ADOTAR
    no_limite = contexto_linha.ContextoAtivo("aaaaaaaaaaaa", AGORA - timedelta(hours=24))
    assert (
        contexto_linha.decidir(no_limite, "bbbbbbbbbbbb", AGORA)
        is contexto_linha.Decisao.PEDIR_TROCA
    )


def test_mesma_origem_mantem() -> None:
    assert contexto_linha.decidir(ATIVO, ATIVO.origem, AGORA) is contexto_linha.Decisao.MANTER


def test_outra_origem_pede_troca_em_uma_linha_e_mantem_a_origem() -> None:
    decisao = contexto_linha.decidir(ATIVO, "bbbbbbbbbbbb", AGORA)
    assert decisao is contexto_linha.Decisao.PEDIR_TROCA
    assert contexto_linha.origem_vigente(ATIVO, "bbbbbbbbbbbb", decisao) == ATIVO.origem
    assert "\n" not in contexto_linha.PERGUNTA
    assert not any(c.isdigit() for c in contexto_linha.PERGUNTA)
    assert "TROCAR" in contexto_linha.PERGUNTA


def test_troca_so_com_confirmacao_explicita() -> None:
    assert contexto_linha.confirmou_troca(" trocar! ")
    assert contexto_linha.confirmou_troca("Trocár")
    assert not contexto_linha.confirmou_troca("quero trocar de passeio")
    assert not contexto_linha.confirmou_troca("sim")
    decisao = contexto_linha.decidir(ATIVO, "bbbbbbbbbbbb", AGORA, confirmou=True)
    assert decisao is contexto_linha.Decisao.TROCAR
    assert contexto_linha.origem_vigente(ATIVO, "bbbbbbbbbbbb", decisao) == "bbbbbbbbbbbb"


# ---------------------------------------------------------------- resumo de 4 linhas


def test_resumo_vazio_tem_quatro_linhas_honestas() -> None:
    linhas = resumo_quarto.linhas(resumo_quarto.ContagemSemana())
    assert len(linhas) == resumo_quarto.LINHAS
    assert linhas[0] == "Escaneamentos únicos do QR do quarto: 0 (sem movimento na semana)."
    assert linhas[1].startswith("Alívio na recepção: 0 dúvidas resolvidas")
    assert (
        linhas[2]
        == "Descoberta local: 0 cliques em parceiros curados e 0 conversas iniciadas com eles."
    )
    assert linhas[3] == (
        "Resultado atribuído à indicação do quarto: 0 atendimentos assumidos e "
        "0 reservas confirmadas."
    )
    assert resumo_quarto.texto(resumo_quarto.ContagemSemana()).count("\n") == 3


def test_resumo_com_movimento_separa_funis_e_valor_em_centavos() -> None:
    c = resumo_quarto.ContagemSemana(
        escaneamentos=42, wifi=20, regras=11, recepcao=1, cliques_parceiros=9,
        conversas_parceiros=1, assumidos=1, reservas=2, valor_estimado_cents=123_450,
    )  # fmt: skip
    linhas = resumo_quarto.linhas(c)
    assert len(linhas) == resumo_quarto.LINHAS
    assert linhas[0].endswith("42 (sem robôs, 1 por pessoa a cada 30 min).")
    assert linhas[1] == (
        "Alívio na recepção: 31 dúvidas resolvidas na tela (Wi-Fi 20, regras e check-out 11); "
        "1 pedido de contato com a recepção."
    )
    assert "9 cliques" in linhas[2] and "1 conversa iniciada" in linhas[2]
    assert linhas[3].endswith(
        "1 atendimento assumido e 2 reservas confirmadas (R$ 1.234,50 estimados pelo parceiro)."
    )
    assert c.to_json()["valor_estimado_cents"] == 123_450
    assert not c.vazio
