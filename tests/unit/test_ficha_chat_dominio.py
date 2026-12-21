"""Chat embutido da Ficha Web (D139): `session_ref`, chips, teto de turnos, alerta de 70% e
telemetria. Domínio puro, sem banco nem rede."""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain import catalog, custos, ficha_chat, ficha_chips, session_ref
from app.domain.catalog import PropertyType
from app.domain.ficha_web import ModoFicha
from app.domain.sharing import VisitorBucket

CHAVE = session_ref.chave("segredo-de-teste-com-tamanho-suficiente-para-o-hmac")
TENANT = uuid.UUID("11111111-2222-3333-4444-555555555555")
OUTRO = uuid.UUID("99999999-2222-3333-4444-555555555555")
AGORA = datetime(2026, 12, 27, 15, 0, tzinfo=UTC)
ENDERECO = "Rua das Gaivotas, 120"


def _prop(**mudanca: object) -> catalog.PropertyData:
    base = catalog.PropertyData(
        code="MA-101", title="Casa Maré Alta", neighborhood="Praia da Enseada",
        photos_url=None, max_guests=8, bedrooms=4, suites=2, bathrooms=3, parking_spots=2,
        has_pool=True, accepts_pets=True, allows_parties=False, ac_in_bedrooms=True,
        has_wifi=True, has_barbecue=True, beach_distance_m=120, public_notes="Portão azul",
        property_type=PropertyType.CASA, address=ENDERECO, postal_code="11260-999",
        sale_price_cents=150_000_000,
    )  # fmt: skip
    return dataclasses.replace(base, **mudanca)  # type: ignore[arg-type]


# --- session_ref: HMAC, prazo, escopo -----------------------------------------------------


def test_session_ref_valido_devolve_o_id_da_sessao() -> None:
    token, sid = session_ref.emitir(CHAVE, TENANT, "MA-101", AGORA)
    assert session_ref.conferir(CHAVE, token, TENANT, "MA-101", AGORA) == sid


def test_assinatura_adulterada_e_recusada() -> None:
    token, _ = session_ref.emitir(CHAVE, TENANT, "MA-101", AGORA)
    corpo, assinatura = token.split(".")
    trocada = ("0" if assinatura[0] != "0" else "1") + assinatura[1:]
    assert session_ref.conferir(CHAVE, f"{corpo}.{trocada}", TENANT, "MA-101", AGORA) is (
        session_ref.Recusa.INVALIDA
    )


def test_carga_adulterada_com_a_assinatura_antiga_e_recusada() -> None:
    token, _ = session_ref.emitir(CHAVE, TENANT, "MA-101", AGORA)
    corpo, assinatura = token.split(".")
    carga = json.loads(base64.urlsafe_b64decode(corpo + "=" * (-len(corpo) % 4)))
    carga["r"] = "MA-102"
    forjado = base64.urlsafe_b64encode(json.dumps(carga).encode()).rstrip(b"=").decode()
    recusa = session_ref.conferir(CHAVE, f"{forjado}.{assinatura}", TENANT, "MA-102", AGORA)
    assert recusa is session_ref.Recusa.INVALIDA


def test_outra_chave_nao_valida_o_token() -> None:
    token, _ = session_ref.emitir(session_ref.chave("x" * 40), TENANT, "MA-101", AGORA)
    assert session_ref.conferir(CHAVE, token, TENANT, "MA-101", AGORA) is (
        session_ref.Recusa.INVALIDA
    )


def test_prazo_de_24h_exatas_vence() -> None:
    token, sid = session_ref.emitir(CHAVE, TENANT, "MA-101", AGORA)
    quase = AGORA + timedelta(hours=24) - timedelta(seconds=1)
    assert session_ref.conferir(CHAVE, token, TENANT, "MA-101", quase) == sid
    vencido = AGORA + timedelta(hours=24)
    assert session_ref.conferir(CHAVE, token, TENANT, "MA-101", vencido) is (
        session_ref.Recusa.EXPIRADA
    )


@pytest.mark.parametrize(("tenant", "ref"), [(OUTRO, "MA-101"), (TENANT, "MA-102")])
def test_escopo_preso_a_imobiliaria_e_ao_imovel(tenant: uuid.UUID, ref: str) -> None:
    token, _ = session_ref.emitir(CHAVE, TENANT, "MA-101", AGORA)
    assert session_ref.conferir(CHAVE, token, tenant, ref, AGORA) is session_ref.Recusa.ESCOPO


@pytest.mark.parametrize("token", [None, "", "a.b.c", "x" * 500, "semponto", "abc.123"])
def test_token_malformado_e_invalido(token: str | None) -> None:
    assert session_ref.conferir(CHAVE, token, TENANT, "MA-101", AGORA) is (
        session_ref.Recusa.INVALIDA
    )


def test_campo_extra_assinado_tambem_e_recusado() -> None:
    carga = {"v": 1, "t": TENANT.hex, "r": "MA-101", "s": "a" * 22, "e": 9_999_999_999,
             "nome": "Maria"}  # fmt: skip
    corpo = base64.urlsafe_b64encode(json.dumps(carga).encode()).rstrip(b"=").decode()
    assinatura = hmac.new(CHAVE, corpo.encode(), hashlib.sha256).hexdigest()
    assert session_ref.conferir(CHAVE, f"{corpo}.{assinatura}", TENANT, "MA-101", AGORA) is (
        session_ref.Recusa.INVALIDA
    )


def test_visitante_tem_prefixo_proprio_e_nao_expoe_o_id() -> None:
    _, sid = session_ref.emitir(CHAVE, TENANT, "MA-101", AGORA)
    visitante = session_ref.visitante(sid)
    assert visitante.startswith("fw-") and len(visitante) == 64
    assert sid not in visitante
    assert session_ref.eh_visitante_da_ficha(visitante)
    assert not session_ref.eh_visitante_da_ficha("a" * 64)  # hash do chat do site
    assert not session_ref.eh_visitante_da_ficha(None)


# --- contexto zero-PII ---------------------------------------------------------------------


def test_contexto_recusa_campo_extra_e_texto_livre() -> None:
    with pytest.raises(ValidationError):
        session_ref.ContextoSessao.model_validate(
            {"ref_imovel": "MA-101", "ultima_mensagem": "meu CPF é 123"}
        )
    with pytest.raises(ValidationError):
        session_ref.ContextoSessao.model_validate(
            {"ref_imovel": "MA-101", "filtros_vistos": ["quero casa com 3 quartos"]}
        )
    with pytest.raises(ValidationError):
        session_ref.ContextoSessao.model_validate({"ref_imovel": "Rua das Gaivotas, 120"})


def test_contexto_guarda_so_codigos_e_nao_repete_topico() -> None:
    ctx = session_ref.ContextoSessao(ref_imovel="MA-101")
    ctx = ctx.com_topico(ficha_chips.Topico.PET).com_topico(ficha_chips.Topico.PET)
    ctx = ctx.com_topico(ficha_chips.Topico.VAGAS)
    assert ctx.filtros_vistos == [ficha_chips.Topico.PET, ficha_chips.Topico.VAGAS]
    assert ctx.topico_pendente is ficha_chips.Topico.VAGAS
    assert set(json.loads(ctx.model_dump_json())) == {
        "ref_imovel", "filtros_vistos", "topico_pendente",
    }  # fmt: skip


def test_ler_contexto_de_outro_imovel_ou_corrompido_comeca_limpo() -> None:
    gravado = session_ref.ContextoSessao(ref_imovel="MA-102").com_topico(ficha_chips.Topico.PET)
    assert session_ref.ler_contexto(gravado.model_dump_json(), "MA-101").filtros_vistos == []
    assert session_ref.ler_contexto(b'{"x": 1}', "MA-101").ref_imovel == "MA-101"
    assert session_ref.ler_contexto(None, "MA-101").topico_pendente is None


# --- chips determinísticos (sem LLM, sem D101) ----------------------------------------------


def test_chips_so_dos_campos_preenchidos() -> None:
    vazio = _prop(accepts_pets=None, has_pool=None, beach_distance_m=None, furnished=None)
    topicos = {c.topico for c in ficha_chips.chips(vazio)}
    assert ficha_chips.Topico.PET not in topicos
    assert ficha_chips.Topico.PISCINA not in topicos
    assert ficha_chips.Topico.PRAIA not in topicos
    assert ficha_chips.Topico.MOBILIADO not in topicos
    assert ficha_chips.Topico.CAPACIDADE in topicos
    assert ficha_chips.resposta(vazio, ficha_chips.Topico.PET) is None


def test_respostas_vem_do_cadastro() -> None:
    prop = _prop()
    assert ficha_chips.resposta(prop, ficha_chips.Topico.CAPACIDADE) == "Acomoda até 8 pessoas."
    assert ficha_chips.resposta(prop, ficha_chips.Topico.QUARTOS) == (
        "4 quartos, 2 suítes, 3 banheiros."
    )
    assert ficha_chips.resposta(prop, ficha_chips.Topico.FESTA) == "Não permite festas."
    assert ficha_chips.resposta(_prop(parking_spots=0), ficha_chips.Topico.VAGAS) == (
        "Não tem vaga de garagem."
    )
    assert ficha_chips.resposta(_prop(max_guests=1), ficha_chips.Topico.CAPACIDADE) == (
        "Acomoda até 1 pessoa."
    )


def test_nenhum_chip_vaza_endereco_cep_notas_ou_preco() -> None:
    prop = _prop()
    textos = [c.rotulo for c in ficha_chips.chips(prop)]
    textos += [ficha_chips.resposta(prop, c.topico) or "" for c in ficha_chips.chips(prop)]
    corpo = " ".join(textos).lower()
    for proibido in ("gaivotas", "11260", "portão", "r$", "1.500.000", "disponív", "/20"):
        assert proibido not in corpo


def test_parse_de_topico_e_lista_fechada() -> None:
    assert ficha_chips.parse("PET") is ficha_chips.Topico.PET
    assert ficha_chips.parse("preco") is None
    assert ficha_chips.parse(None) is None


# --- teto de turnos, degradação e entrada única --------------------------------------------


def test_teto_de_12_turnos() -> None:
    assert ficha_chat.estado(turnos_usados=11, llm_pausado=False) is ficha_chat.EstadoChat.ATIVO
    assert ficha_chat.estado(turnos_usados=12, llm_pausado=False) is ficha_chat.EstadoChat.LIMITE
    assert ficha_chat.turnos_restantes(12) == 0
    assert ficha_chat.turnos_restantes(30) == 0
    assert ficha_chat.turnos_restantes(0) == ficha_chat.TETO_TURNOS


def test_pausa_do_llm_vence_o_teto() -> None:
    assert ficha_chat.estado(turnos_usados=0, llm_pausado=True) is ficha_chat.EstadoChat.PAUSADO
    assert ficha_chat.estado(turnos_usados=50, llm_pausado=True) is (ficha_chat.EstadoChat.PAUSADO)


def test_chat_so_no_modo_galeria_chat() -> None:
    assert ficha_chat.chat_ligado(ModoFicha.GALERIA_CHAT)
    assert not ficha_chat.chat_ligado(ModoFicha.GALERIA)
    assert not ficha_chat.chat_ligado(ModoFicha.OFF)


def test_entrada_limpa_controle_e_corta() -> None:
    assert ficha_chat.entrada("  oi\u200b\x00 tudo\tbem  ") == "oi tudo bem"
    assert len(ficha_chat.entrada("a" * 5000)) == 1000
    assert ficha_chat.CANAL == "web"


def test_beacon_aceita_so_a_galeria() -> None:
    assert ficha_chat.parse_beacon("gallery_swiped") is ficha_chat.EventoFicha.GALLERY_SWIPED
    assert ficha_chat.parse_beacon("faq_chip_clicked") is None  # contado no servidor
    assert ficha_chat.parse_beacon("view") is None


def test_so_gente_sem_dnt_conta() -> None:
    assert ficha_chat.conta(VisitorBucket.HUMANO, nao_rastrear=False)
    assert not ficha_chat.conta(VisitorBucket.HUMANO, nao_rastrear=True)
    assert not ficha_chat.conta(VisitorBucket.PREVIEW, nao_rastrear=False)
    assert not ficha_chat.conta(VisitorBucket.OUTRO, nao_rastrear=False)


# --- alerta preventivo de 70% ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("gasto", "teto", "preco", "esperado"),
    [
        ("0", None, True, custos.EstadoTeto.SEM_TETO),
        ("90", "100", False, custos.EstadoTeto.SEM_PRECO),
        ("69.99", "100", True, custos.EstadoTeto.ABAIXO),
        ("70", "100", True, custos.EstadoTeto.ALERTA_70),
        ("99.99", "100", True, custos.EstadoTeto.ALERTA_70),
        ("100", "100", True, custos.EstadoTeto.ATINGIDO),
    ],
)
def test_estado_do_teto(gasto: str, teto: str | None, preco: bool, esperado: object) -> None:
    valor = Decimal(teto) if teto is not None else None
    assert custos.estado_teto(Decimal(gasto), valor, preco_configurado=preco) is esperado
