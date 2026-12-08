# Cotação determinística por código citado e recálculo (D068).
# Valor, pacote, bloqueio e aviso legal vêm só do cálculo — nunca do LLM.
from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

from app.adapters.fake_llm import FakeLLM
from app.domain.catalog import BlockData, PropertyData, PropertyType, RateData
from app.domain.decision import Action, Decision, HandoffReason
from app.domain.extraction import nights_from_text
from app.domain.holidays import impossible_date_in_text
from app.domain.modality import Modality
from app.domain.render import LEGAL_NOTICE, QUOTE_UNAVAILABLE, operational_rule
from app.domain.state import ConversationState
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 7)
TEMP = (Modality.TEMPORADA,)

elem: dict[str, Any] = {
    "code": "AP265",
    "title": "Apartamento para Temporada, Bertioga",
    "neighborhood": "Riviera de São Lourenço",
    "photos_url": None,
    "max_guests": 6,
    "bedrooms": 3,
    "suites": 1,
    "bathrooms": 2,
    "parking_spots": 2,
    "has_pool": True,
    "accepts_pets": None,
    "allows_parties": None,
    "ac_in_bedrooms": None,
    "has_wifi": None,
    "has_barbecue": None,
    "beach_distance_m": None,
    "public_notes": None,
    "modalities": TEMP,
    "property_type": PropertyType.APARTAMENTO,
}
PROP = PropertyData(**elem)


def rate(
    code: str,
    start: date,
    end: date,
    daily: int,
    *,
    min_nights: int = 1,
    pkg_name: str | None = None,
    pkg_cents: int | None = None,
    closed: bool = False,
    cleaning: int = 0,
) -> RateData:
    return RateData(
        property_code=code,
        start_date=start,
        end_date=end,
        daily_cents=daily,
        min_nights=min_nights,
        package_name=pkg_name,
        package_cents=pkg_cents,
        package_closed=closed,
        cleaning_fee_cents=cleaning,
    )


RATE_REVEILLON = rate(
    "AP265",
    date(2026, 12, 28),
    date(2027, 1, 3),
    460_000,
    min_nights=10,
    pkg_name="Reveillon",
    pkg_cents=4_025_000,
    closed=True,
)
RATE_JAN = rate("AP265", date(2027, 1, 4), date(2027, 2, 5), 85_000)
RATE_FEV = rate("AP265", date(2027, 2, 5), date(2027, 2, 14), 120_000)
ALL_RATES = [RATE_REVEILLON, RATE_JAN, RATE_FEV]

CATALOG = Catalog("0" * 64, [PROP], ALL_RATES, [])
BLOCKED_CATALOG = Catalog(
    "0" * 64,
    [PROP],
    ALL_RATES,
    [BlockData("AP265", date(2026, 12, 28), date(2027, 1, 2))],
)

ENGINE = ConversationEngine(None)  # type: ignore[arg-type]


def ctx(
    state: ConversationState,
    text: str | None = None,
    catalog: Catalog | None = None,
    modality: Modality = Modality.TEMPORADA,
) -> TurnContext:
    return TurnContext(
        today=TODAY,
        tenant_name="Lindo Imóveis Litoral",
        assistant_name="Lia",
        tone="formal",
        privacy_url="https://x/p",
        first_response=False,
        state=state,
        history=[],
        new_text=text,
        catalog=catalog if catalog is not None else CATALOG,
        data_fresh=True,
        modalities=(modality,),
    )


def dec(action: Action, state: ConversationState, code: str | None = None) -> Decision:
    return Decision(action=action, state=state, property_code=code)


def st(
    ci: date | None = None,
    co: date | None = None,
    guests: int | None = None,
    active: str | None = None,
    modality: Modality = Modality.TEMPORADA,
) -> ConversationState:
    base = ConversationState()
    slots = base.slots.model_copy(
        update={
            "check_in": ci,
            "check_out": co,
            "guests": guests,
            "modality": modality,
        }
    )
    return base.model_copy(update={"slots": slots, "active_listing_code": active})


def run_quote(
    state: ConversationState,
    text: str | None = None,
    code: str | None = None,
    action: Action = Action.ASK,
    catalog: Catalog | None = None,
) -> TurnResult | None:
    return ENGINE._focused_quote(ctx(state, text, catalog=catalog), dec(action, state, code))


def test_citacao_por_codigo_com_datas_cota_o_pacote() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 3), guests=6)
    result = run_quote(state, text="quanto fica o AP265?", code="AP265")
    assert result is not None
    assert result.text.endswith(LEGAL_NOTICE)
    assert result.search_query is not None
    assert result.search_query["property_code"] == "AP265"
    assert result.state.last_offered == ["AP265"]
    assert "Pacote *Reveillon*" in result.text
    assert "40.250,00" in result.text
    assert "Estimativa" in result.text
    assert "(6 noites" in result.text
    assert result.state.active_listing_code == "AP265"


def test_travessia_de_faixas_soma_as_diarias_certas() -> None:
    state = st(ci=date(2027, 2, 3), co=date(2027, 2, 10), guests=4)
    result = run_quote(state, text="quanto fica de 03/02 a 10/02?", code="AP265")
    assert result is not None
    assert "7.700,00" in result.text
    assert "(7 noites" in result.text


def test_imovel_bloqueado_devolve_aviso_explicite_sem_valor() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 2), guests=4)
    result = run_quote(
        state, text="quanto fica o AP265 no reveillon?", code="AP265", catalog=BLOCKED_CATALOG
    )
    assert result is not None
    assert result.text == QUOTE_UNAVAILABLE
    assert "R$" not in result.text
    assert result.state.active_listing_code == "AP265"
    assert result.state.last_offered == []


def test_recotacao_por_duracao_sem_citar_codigo() -> None:
    state = st(ci=date(2027, 1, 10), guests=4, active="AP265")
    result = run_quote(state, text="e se fossem 6 noites?")
    assert result is not None
    assert "(6 noites" in result.text
    assert result.text.endswith(LEGAL_NOTICE)
    assert result.search_query is not None
    assert result.search_query["property_code"] == "AP265"


def test_recotacao_exige_duracao_e_foco() -> None:
    sem_noites = st(ci=date(2027, 1, 10), active="AP265")
    assert run_quote(sem_noites, text="e agora?") is None
    sem_foco = st(ci=date(2027, 1, 10), guests=4)
    assert run_quote(sem_foco, text="e se fossem 6 noites?") is None


def test_passagem_ao_corretor_nao_interferida() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 3), guests=6)
    assert run_quote(state, action=Action.HANDOFF, code="AP265") is None


def test_modalidade_errada_nao_cota() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 3), guests=6, modality=Modality.VENDA)
    assert run_quote(state, code="AP265") is None


def test_nights_from_text() -> None:
    assert nights_from_text("ficar 6 noites") == 6
    assert nights_from_text("quero 30 noites") == 30
    assert nights_from_text("99 noites") is None
    assert nights_from_text("0 noites") is None


# --- Ajustes finos da D068 (rodada E2E na VPS: S05 e S06) ----------------------------------


def test_cotacao_focada_preenche_o_resultado_estruturado() -> None:
    """S05: o card da cotação focada vai também em `search` (painel, rastreio e E2E)."""
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4)
    result = run_quote(state, text="quanto fica o AP265?", code="AP265")
    assert result is not None and result.search is not None and result.focused_quote
    (offer,) = result.search.offers
    assert offer.property.code == "AP265" and offer.availability_confirmed
    assert offer.quote.total_cents == 960_000  # 8 noites x R$ 1.200,00
    assert not result.search.data_stale and not result.search.over_budget


def test_codigo_citado_numa_busca_com_pedido_de_preco_cota_e_fixa_o_foco() -> None:
    """S05 real: "quanto fica o AP265 de 05/02 a 13/02 para 4?" decide uma busca sem
    `property_code`; o código citado vem da extração e a cotação focada roda mesmo assim."""
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4)
    state = state.model_copy(update={"presented_listings": ["AP265"]})
    engine_ctx = ctx(state, "quanto fica o AP265 de 05/02 a 13/02 para 4 pessoas?")
    result = ENGINE._focused_quote(engine_ctx, dec(Action.SEARCH, state), refers_to="AP265")
    assert result is not None and result.state.active_listing_code == "AP265"
    assert result.search is not None and result.search.offers[0].property.code == "AP265"
    sem_preco = ctx(state, "o AP265 tem piscina?")
    assert ENGINE._focused_quote(sem_preco, dec(Action.SEARCH, state), refers_to="AP265") is None


def test_recotacao_vale_quando_a_ia_nao_entendeu_mas_o_texto_diz_as_noites() -> None:
    """S06 real: a IA não classificou "e se fossem 6 noites?" e o fluxo ia para a passagem de
    esclarecimento; com noites explícitas e imóvel em foco, o recálculo é determinístico."""
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4, active="AP265")
    clarification = Decision(Action.HANDOFF, state, reason=HandoffReason.CLARIFICATION)
    result = ENGINE._focused_quote(ctx(state, "e se fossem 6 noites?"), clarification)
    assert result is not None and "(6 noites" in result.text and result.handoff is None
    assert result.search is not None and result.search.offers[0].quote.total_cents == 720_000
    pedido = Decision(Action.HANDOFF, state, reason=HandoffReason.NEGOTIATE)
    assert ENGINE._focused_quote(ctx(state, "faz 6 noites por menos?"), pedido) is None


def test_recotacao_usa_a_unica_opcao_oferecida_como_foco() -> None:
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4)
    state = state.model_copy(update={"last_offered": ["AP265"], "presented_listings": ["AP265"]})
    result = run_quote(state, text="e se fossem 6 noites?")
    assert result is not None and result.state.active_listing_code == "AP265"


async def test_s05_s06_em_dois_turnos_no_motor_de_verdade() -> None:
    """Os dois turnos da bateria E2E, com o estado passando adiante (FakeLLM)."""
    engine, state = ConversationEngine(FakeLLM()), ConversationState()
    results = []
    for text in ("Quanto fica o AP265 de 05/02 a 13/02 para 4 pessoas?", "e se fossem 6 noites?"):
        result = await engine.run(ctx(state, text))
        state = result.state
        results.append(result)
    s05, s06 = results
    assert s05.search is not None and [o.property.code for o in s05.search.offers] == ["AP265"]
    assert "(8 noites" in s05.text and s05.state.active_listing_code == "AP265"
    assert s06.handoff is None and "(6 noites" in s06.text and s06.text.endswith(LEGAL_NOTICE)
    assert s06.search is not None and s06.search.offers[0].quote.total_cents == 720_000


def test_cotacao_com_datas_vencidas_avisa_disponibilidade_a_confirmar() -> None:
    """RF13: como o card da busca, a cotação focada não afirma disponibilidade com dados
    vencidos (não confirmados há mais de 24 h)."""
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4)
    stale = ctx(state, "quanto fica o AP265?")
    stale = replace(stale, data_fresh=False)
    result = ENGINE._focused_quote(stale, dec(Action.ASK, state, "AP265"))
    assert result is not None and "Disponibilidade a confirmar com o corretor." in result.text
    assert result.search is not None and result.search.data_stale
    fresh = run_quote(state, text="quanto fica o AP265?", code="AP265")
    assert fresh is not None and "Disponibilidade a confirmar" not in fresh.text


# --- S10 da bateria E2E: borda de bloqueio do AP1096 (D068) -------------------------------

S10_BLOCK = BlockData("AP265", date(2027, 1, 14), date(2027, 1, 18))
S10_CATALOG = Catalog("0" * 64, [PROP], ALL_RATES, [S10_BLOCK])


async def _turns(texts: list[str], catalog: Catalog) -> list[TurnResult]:
    engine, state, results = ConversationEngine(FakeLLM()), ConversationState(), []
    for text in texts:
        result = await engine.run(ctx(state, text, catalog=catalog))
        state = result.state
        results.append(result)
    return results


async def test_codigo_com_datas_na_frase_cota_sem_palavra_de_preco() -> None:
    """S10 borda: "e o AP265 de 15/01/2027 a 20/01/2027?" cruza o bloqueio (14→18): avisa que
    está reservado, sem pedir o número de pessoas e sem valor."""
    (result,) = await _turns(["e o AP265 de 15/01/2027 a 20/01/2027?"], S10_CATALOG)
    assert result.text == QUOTE_UNAVAILABLE and result.state.active_listing_code == "AP265"


async def test_continuacao_com_datas_novas_recota_o_imovel_em_foco() -> None:
    """S10 pós-borda: "e de 18/01/2027 a 22/01/2027?" começa no dia da saída do bloqueio
    (saída exclusiva): está livre e vem o card, não a pergunta de pessoas."""
    blocked, free = await _turns(
        ["e o AP265 de 15/01/2027 a 20/01/2027?", "e de 18/01/2027 a 22/01/2027?"], S10_CATALOG
    )
    assert blocked.text == QUOTE_UNAVAILABLE
    assert free.search is not None and [o.property.code for o in free.search.offers] == ["AP265"]
    assert "(4 noites, 18/01/2027 a 22/01/2027)" in free.text and free.text.endswith(LEGAL_NOTICE)


async def test_pergunta_de_atributo_com_codigo_e_datas_nao_vira_cotacao() -> None:
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4, active="AP265")
    attribute = Decision(Action.ANSWER_ATTRIBUTE, state, property_code="AP265")
    text = "o AP265 de 05/02/2027 a 13/02/2027 tem piscina?"
    assert ENGINE._focused_quote(ctx(state, text), attribute, new_dates=True) is None


def test_busca_nova_com_datas_sem_continuacao_nao_prende_ao_foco() -> None:
    """Sem "e …" e sem código, datas novas são uma busca nova (não recota o imóvel em foco)."""
    state = st(ci=date(2027, 1, 18), co=date(2027, 1, 22), guests=4, active="AP265")
    text = "Quero ver opções de 18/01/2027 a 22/01/2027 para 4 pessoas"
    assert (
        ENGINE._focused_quote(ctx(state, text), dec(Action.SEARCH, state), new_dates=True) is None
    )


def test_card_da_cotacao_tem_bairro_uma_vez_e_estimativa_na_propria_linha() -> None:
    """O card do 3f77be7 repetia o bairro (já vem nos detalhes) e grudava "Estimativa" nele."""
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4)
    result = run_quote(state, text="quanto fica o AP265?", code="AP265")
    assert result is not None
    assert result.text.count("Riviera de São Lourenço") == 1
    assert "\nEstimativa: R$ 9.600,00 (8 noites, 05/02/2027 a 13/02/2027)" in result.text


# --- Modalidade implícita no imóvel citado (bateria E2E da lindo, D077) -------------------

THREE = (Modality.TEMPORADA, Modality.LOCACAO_ANUAL, Modality.VENDA)


async def test_codigo_so_de_temporada_dispensa_a_pergunta_de_modalidade() -> None:
    """Imobiliária com três modalidades: "quanto fica o AP265 de 05/02 a 13/02?" sem a IA dizer
    a modalidade cota direto; o AP265 só é oferecido em temporada (fato do catálogo)."""
    engine = ConversationEngine(FakeLLM())
    turn = replace(ctx(ConversationState(), "quanto fica o AP265 de 05/02/2027 a 13/02/2027?"),
                   modalities=THREE)  # fmt: skip
    result = await engine.run(turn)
    assert result.state.slots.modality is Modality.TEMPORADA
    assert result.search is not None and result.search.offers[0].property.code == "AP265"


async def test_codigo_em_duas_modalidades_continua_perguntando() -> None:
    both = replace(PROP, modalities=(Modality.TEMPORADA, Modality.VENDA))
    catalog = Catalog("0" * 64, [both], ALL_RATES, [])
    turn = replace(ctx(ConversationState(), "quanto fica o AP265?", catalog=catalog),
                   modalities=THREE)  # fmt: skip
    result = await ConversationEngine(FakeLLM()).run(turn)
    assert result.state.slots.modality is None and result.search is None


async def test_codigo_acima_da_lotacao_nao_cota_e_avisa() -> None:
    """D078 (suíte A05): o AP265 comporta 6; para 9 pessoas não sai card dele, e a resposta diz
    a lotação do cadastro antes do que a busca encontrar."""
    engine = ConversationEngine(FakeLLM())
    text = "quanto fica o AP265 para 9 pessoas de 05/02/2027 a 13/02/2027?"
    result = await engine.run(ctx(ConversationState(), text))
    assert result.text.startswith("O AP265 acomoda até 6 pessoas")
    assert result.search is None or "AP265" not in [o.property.code for o in result.search.offers]


# --- Achados da suíte de validação (D078): B02, B03, B05 e A07 ----------------------------


def test_data_impossivel_nao_vira_cotacao_de_outra_data() -> None:
    assert impossible_date_in_text("de 30/02/2027 a 04/03/2027")
    assert impossible_date_in_text("31/04 a 02/05")
    assert not impossible_date_in_text("de 28/02/2027 a 04/03/2027")
    assert not impossible_date_in_text("29/02 a 02/03")  # sem ano: algum ano bissexto aceita


async def test_data_impossivel_pede_as_datas_de_novo() -> None:
    (result,) = await _turns(["quanto fica o AP265 de 30/02/2027 a 04/03/2027?"], CATALOG)
    assert "R$" not in result.text and result.text.endswith("(ex.: 28/12 a 02/01).")
    assert result.state.active_listing_code == "AP265"


async def test_preco_sem_periodo_pede_as_datas_com_o_imovel_em_foco() -> None:
    (result,) = await _turns(["Qual o valor da diária do AP265?"], CATALOG)
    assert result.text.startswith("Para quais datas?") and "R$" not in result.text
    assert result.state.active_listing_code == "AP265"


async def test_continuacao_com_mais_hospedes_recota_o_mesmo_imovel() -> None:
    first, more = await _turns(
        ["quanto fica o AP265 de 05/02/2027 a 10/02/2027 para 4 pessoas?",
         "e se formos 6 pessoas?"], CATALOG,
    )  # fmt: skip
    assert first.search is not None and more.search is not None
    assert [o.property.code for o in more.search.offers] == ["AP265"]
    assert more.search.offers[0].quote.total_cents == first.search.offers[0].quote.total_cents


def test_regra_operacional_vem_da_aba_regras_e_nao_do_horario_de_atendimento() -> None:
    rules = {"check-in": "entrada a partir das 14h.", "cancelamento": "até 30 dias antes."}
    assert operational_rule(rules, "qual o horário de check-in?") == (
        "Check-in: entrada a partir das 14h."
    )
    assert operational_rule(rules, "como funciona o cancelamento?") == (
        "Cancelamento: até 30 dias antes."
    )
    assert operational_rule(rules, "qual o horário de atendimento?") is None


# --- Rodada final com k=3: continuações que a IA leu como atributo ou negociação (D078) -----


def test_atributo_de_preco_anotado_pela_ia_vira_cotacao() -> None:
    """A04/B05/B07: a IA anotou "valor para 6 pessoas" como atributo; é pedido de preço."""
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 10), guests=6, active="AP265")
    attribute = Decision(Action.ANSWER_ATTRIBUTE, state, property_code="AP265",
                         attribute="valor para 6 pessoas")  # fmt: skip
    result = ENGINE._focused_quote(ctx(state, "e se formos 6 pessoas?"), attribute, new_guests=True)
    assert result is not None and result.search is not None and result.focused_quote
    real_attribute = Decision(Action.ANSWER_ATTRIBUTE, state, property_code="AP265",
                              attribute="piscina aquecida")  # fmt: skip
    assert ENGINE._focused_quote(ctx(state, "e tem piscina aquecida?"), real_attribute) is None


def test_duracao_lida_como_negociacao_recota_mas_desconto_vai_ao_corretor() -> None:
    """S06: "e se fossem 6 noites?" lido como negociação recota; "e se fossem 6 noites com
    desconto?" continua com o corretor."""
    state = st(ci=date(2027, 2, 5), co=date(2027, 2, 13), guests=4, active="AP265")
    negotiate = Decision(Action.HANDOFF, state, reason=HandoffReason.NEGOTIATE)
    result = ENGINE._focused_quote(ctx(state, "e se fossem 6 noites?"), negotiate)
    assert result is not None and "(6 noites" in result.text
    assert (
        ENGINE._focused_quote(ctx(state, "e se fossem 6 noites com desconto?"), negotiate) is None
    )
