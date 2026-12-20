"""Modalidades (D052): temporada, locação anual e venda, resolvidas pelo código."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.catalog import PropertyData, PropertyType, SortOrder, parse_property_type
from app.domain.decision import LISTING_CRITERIA, Action, HandoffReason, decide
from app.domain.extraction import Extraction, IntentKind, SlotsUpdate, parse_extraction
from app.domain.listing import ListingQuery, monthly_total_cents, search_listings
from app.domain.modality import (
    DEFAULT_MODALITIES,
    InvalidModalityError,
    Modality,
    join_options,
    normalize,
    parse_list,
    parse_modality,
    rental_in_text,
    stocked,
)
from app.domain.search import Attribute
from app.domain.state import ConversationState, with_modality
from app.importer.listing_sample import build_listing_sample
from app.importer.sample import build_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 4)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)
LISTINGS = build_listing_sample().properties


def ext(
    intent: IntentKind = IntentKind.SEARCH, refers_to: str | None = None, **slots: object
) -> Extraction:
    return Extraction(
        intent=intent, slots_update=SlotsUpdate.model_validate(slots), refers_to=refers_to
    )


# --- Modalidades e tipos -----------------------------------------------------------------


def test_parse_and_normalize_modalities() -> None:
    assert parse_modality(" Locação anual ") is Modality.LOCACAO_ANUAL
    assert parse_modality("Compra") is Modality.VENDA
    with pytest.raises(InvalidModalityError):
        parse_modality("aluguel")  # ambíguo: não adivinhamos
    assert parse_list("Venda, Locação anual") == (Modality.LOCACAO_ANUAL, Modality.VENDA)
    assert parse_list("temporada e venda") == (Modality.TEMPORADA, Modality.VENDA)
    assert normalize([]) == DEFAULT_MODALITIES  # retrocompatível: só temporada
    assert normalize(["venda", "xyz", "venda"]) == (Modality.VENDA,)
    assert join_options(["a", "b", "c"]) == "a, b ou c" and join_options(["a"]) == "a"
    assert parse_property_type("Apto") is PropertyType.APARTAMENTO
    assert parse_property_type("Sobrado") is PropertyType.CASA
    assert parse_property_type("castelo") is None


def test_extraction_accepts_modality_fields_and_drops_unknown_values() -> None:
    parsed = parse_extraction({
        "intent": "search", "refers_to": None, "attribute_asked": None,
        "slots_update": {"modality": "venda", "property_type": "casa", "bedrooms_min": 3,
                         "budget_max_brl": 900_000},
    })  # fmt: skip
    assert parsed is not None and parsed.slots_update.modality is Modality.VENDA
    assert parsed.slots_update.bedrooms_min == 3
    odd = parse_extraction({
        "intent": "visit", "refers_to": "1", "attribute_asked": None,
        "slots_update": {"modality": "indefinido", "property_type": "castelo", "bedrooms_min": 0},
    })  # fmt: skip
    assert odd is not None and odd.intent is IntentKind.VISIT
    assert odd.slots_update.modality is None and odd.slots_update.property_type is None
    assert odd.slots_update.bedrooms_min is None


# --- Busca de venda e locação anual ---------------------------------------------------------


def test_listing_search_filters_by_modality_type_area_bedrooms_and_budget() -> None:
    sale = search_listings(ListingQuery(Modality.VENDA), LISTINGS)
    assert [o.property.code for o in sale.offers] == ["LT08", "LT03", "LT01"]  # menor preço
    houses = search_listings(
        ListingQuery(Modality.VENDA, PropertyType.CASA, "Maitinga, Indaiá ou Riviera", 3),
        LISTINGS,
    )
    assert [o.property.code for o in houses.offers] == ["LT01", "LT02", "LT06"]
    budget = search_listings(
        ListingQuery(Modality.VENDA, PropertyType.CASA, bedrooms_min=3,
                     budget_max_cents=90_000_000), LISTINGS,
    )  # fmt: skip
    assert [o.property.code for o in budget.offers] == ["LT01"] and not budget.over_budget
    rent = search_listings(
        ListingQuery(Modality.LOCACAO_ANUAL, required=frozenset({Attribute.PET})), LISTINGS
    )
    assert [o.property.code for o in rent.offers] == ["LT08", "LT04", "LT03"]
    assert all(o.price_cents == o.property.monthly_rent_cents for o in rent.offers)


def test_listing_over_budget_and_no_results() -> None:
    cheap = search_listings(ListingQuery(Modality.VENDA, budget_max_cents=100_000), LISTINGS)
    assert cheap.over_budget and len(cheap.offers) == 3
    assert all(o.over_budget for o in cheap.offers)
    none = search_listings(ListingQuery(Modality.VENDA, PropertyType.TERRENO), LISTINGS)
    assert none.offers == ()
    season_only = search_listings(ListingQuery(Modality.VENDA), build_sample(2026).properties)
    assert season_only.offers == ()  # casas de temporada não aparecem como venda


def test_listing_cards_show_registered_prices_and_fees() -> None:
    rent = search_listings(
        ListingQuery(Modality.LOCACAO_ANUAL, PropertyType.APARTAMENTO, "Riviera"), LISTINGS
    )
    (offer,) = rent.offers
    assert monthly_total_cents(offer) == 450_000 + 90_000 + 15_000
    text = render.render_listings(rent)
    assert "Aluguel: R$ 4.500,00 por mês" in text
    assert "Condomínio: R$ 900,00 por mês · IPTU: R$ 150,00 por mês" in text
    assert "Total mensal estimado: R$ 5.550,00" in text and render.LEGAL_NOTICE in text
    sale = render.render_listings(
        search_listings(ListingQuery(Modality.VENDA, bedrooms_min=5), LISTINGS)
    )
    assert (
        "Valor de venda: R$ 2.400.000,00" in sale and "Casa · 5 quartos · 4 vagas · Indaiá" in sale
    )
    assert "Total mensal" not in sale


# --- Decisão ----------------------------------------------------------------------------


def test_season_only_tenant_keeps_original_flow() -> None:
    first = decide(ext(property_type="casa"), ConversationState(), today=TODAY)
    assert first.action is Action.ASK and first.missing == ("check_in", "check_out", "guests")
    assert first.state.slots.modality is Modality.TEMPORADA
    done = decide(
        ext(check_in="2026-12-20", check_out="2026-12-24", guests=4), first.state, today=TODAY
    )
    assert done.action is Action.SEARCH


def test_ambiguous_request_in_multi_modality_tenant_asks_only_the_modality() -> None:
    # D064 (opção C): com filtros úteis (tipo/quartos), vale buscar já; a resposta oferece
    # refinar a modalidade/faixa.
    decision = decide(ext(property_type="casa", bedrooms_min=4), ConversationState(),
                      today=TODAY, enabled=BOTH)  # fmt: skip
    assert decision.action is Action.SEARCH and decision.search_partial
    assert decision.state.slots.bedrooms_min == 4  # o pedido não se perde
    asked = decide(ext(IntentKind.ASK_ATTRIBUTE, required=["piscina"]), ConversationState(),
                   today=TODAY, enabled=BOTH)  # fmt: skip
    assert asked.action is Action.ASK and asked.missing == ("modality",)
    answer = decide(ext(modality="venda"), decision.state, today=TODAY, enabled=BOTH)
    assert answer.action is Action.SEARCH and answer.state.slots.modality is Modality.VENDA


@pytest.mark.parametrize("modality", [Modality.VENDA, Modality.LOCACAO_ANUAL])
def test_sale_and_rent_search_right_away_without_dates(modality: Modality) -> None:
    decision = decide(ext(modality=str(modality), property_type="casa"), ConversationState(),
                      today=TODAY, enabled=BOTH)  # fmt: skip
    assert decision.action is Action.SEARCH and decision.missing == ()
    assert decision.state.slots.check_in is None and decision.state.slots.guests is None
    # Só "quero comprar"/"quero alugar por ano": pergunta o que procura em vez de listar tudo.
    bare = decide(ext(modality=str(modality)), ConversationState(), today=TODAY, enabled=BOTH)
    assert bare.action is Action.ASK and bare.missing == (LISTING_CRITERIA,)


def test_single_listing_modality_is_assumed_and_greeting_asks_what_they_want() -> None:
    hello = decide(ext(IntentKind.SMALLTALK), ConversationState(), today=TODAY,
                   enabled=(Modality.VENDA,))  # fmt: skip
    assert hello.action is Action.ASK and hello.missing == (LISTING_CRITERIA,)
    assert hello.state.slots.modality is Modality.VENDA
    search = decide(ext(property_type="casa"), hello.state, today=TODAY, enabled=(Modality.VENDA,))
    assert search.action is Action.SEARCH


def test_unsupported_modality_is_refused_politely_without_handoff() -> None:
    decision = decide(ext(modality="temporada", check_in="2026-12-28", check_out="2027-01-02"),
                      ConversationState(), today=TODAY, enabled=BOTH)  # fmt: skip
    assert decision.action is Action.UNSUPPORTED_MODALITY
    assert decision.requested_modality is Modality.TEMPORADA
    assert decision.state.slots.modality is None
    text = render.unsupported_modality(Modality.TEMPORADA, BOTH)
    assert "não temos opções de aluguel por temporada" in text
    assert "locação anual e venda" in text
    season = decide(ext(modality="venda"), ConversationState(), today=TODAY)
    assert season.action is Action.UNSUPPORTED_MODALITY  # imobiliária só de temporada
    assert season.state.slots.modality is Modality.TEMPORADA


@pytest.mark.parametrize(
    ("intent", "reason"),
    [(IntentKind.VISIT, HandoffReason.VISIT), (IntentKind.PROPOSAL, HandoffReason.PROPOSAL)],
)
def test_visit_and_proposal_hand_off(intent: IntentKind, reason: HandoffReason) -> None:
    state = with_modality(ConversationState(), Modality.VENDA).model_copy(
        update={"last_offered": ["LT01", "LT02"]}
    )
    decision = decide(ext(intent, refers_to="1"), state, today=TODAY, enabled=BOTH)
    assert decision.action is Action.HANDOFF and decision.reason is reason
    assert decision.property_code == "LT01"


def test_ask_modality_lists_only_enabled_options() -> None:
    assert render.ask_modality(BOTH) == (
        "Para eu te ajudar melhor: você procura imóvel para locação anual ou compra?"
    )
    assert "temporada (aluguel por dias)" in render.ask_modality(tuple(Modality))


# --- Motor com o FakeLLM ------------------------------------------------------------------


async def _turns(texts: list[str], modalities: tuple[Modality, ...]) -> list[TurnResult]:
    engine = ConversationEngine(FakeLLM())
    data = build_listing_sample()
    catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks)
    state, results = ConversationState(), list[TurnResult]()
    for index, text in enumerate(texts):
        ctx = TurnContext(
            today=TODAY, tenant_name="Imobiliária Demo Litoral", assistant_name="Lia",
            tone="formal", privacy_url="https://x/p", first_response=index == 0, state=state,
            history=[], new_text=text, catalog=catalog, data_fresh=True, modalities=modalities,
        )  # fmt: skip
        result = await engine.run(ctx)
        state = result.state
        results.append(result)
    return results


async def test_engine_sale_and_rent_flows_end_to_end() -> None:
    ask, sale, visit = await _turns(
        ["Oi! Quero uma casa de 4 quartos.", "quero comprar",
         "Gostei da primeira opção. Posso agendar uma visita?"], BOTH,
    )  # fmt: skip
    assert "compra" in ask.text and "Para quais datas" not in ask.text
    assert sale.listing is not None and sale.search is None
    assert "Valor de venda: R$" in sale.text and "(LT02)" in sale.text
    assert visit.handoff is not None and visit.handoff.reason == "visit"
    (rent,) = await _turns(["Procuro apartamento para alugar por ano, até R$ 5.000 por mês"], BOTH)
    assert "Aluguel: R$" in rent.text and "Valor de venda" not in rent.text
    (refused,) = await _turns(["Casa para o Réveillon para 6 pessoas"], BOTH)
    assert "não temos opções de aluguel por temporada" in refused.text
    assert refused.handoff is None


@pytest.mark.parametrize(
    "text",
    [
        "Gostei da primeira. Dá para usar FGTS no financiamento?",
        "Aceitam permuta por um apartamento em Santos?",
        "Quero fazer uma proposta pela segunda",
        "Posso alugar a primeira com seguro-fiança em vez de fiador?",
        "Quero agendar uma visita na terceira",
    ],
)
async def test_sale_and_rent_triggers_hand_off_instead_of_generic_reply(text: str) -> None:
    _, result = await _turns(["quero comprar casa", text], BOTH)
    assert result.handoff is not None and result.handoff.reason in {
        "proposal",
        "visit",
        "guarantee",
    }
    # D129: permuta é proposta detectada sem IA: template fixo, sem negociar.
    opening = "Anotei sua proposta" if "permuta" in text else "Vou passar sua conversa"
    assert result.text.startswith(opening)


# --- Valor informado com tolerância de 10% (D053) -----------------------------------------


def _apartments(*prices_reais: int) -> list[PropertyData]:
    return [
        replace(LISTINGS[2], code=f"AP{i:02d}", modalities=(Modality.VENDA,),
                sale_price_cents=price * 100)
        for i, price in enumerate(prices_reais, start=1)
    ]  # fmt: skip


def test_budget_orders_closest_below_first_then_up_to_ten_percent_above() -> None:
    catalog = _apartments(300_000, 690_000, 780_000, 750_000, 850_000, 900_000)
    outcome = search_listings(ListingQuery(Modality.VENDA, budget_max_cents=80_000_000), catalog)
    prices = [o.price_cents // 100 for o in outcome.offers]
    assert prices == [780_000, 750_000, 690_000]  # do mais próximo de 800 mil para baixo
    assert not outcome.over_budget and not any(o.within_margin for o in outcome.offers)
    few = _apartments(300_000, 850_000, 870_000, 881_000)
    tolerant = search_listings(ListingQuery(Modality.VENDA, budget_max_cents=80_000_000), few)
    assert [(o.price_cents // 100, o.within_margin) for o in tolerant.offers] == [
        (300_000, False), (850_000, True), (870_000, True),
    ]  # fmt: skip  # 881 mil passa dos 10%
    text = render.render_listings(tolerant)
    assert text.count("Até 10% acima do valor informado.") == 2
    assert "Acima do valor informado." not in text


def test_nothing_within_ten_percent_falls_back_to_closest_above() -> None:
    outcome = search_listings(
        ListingQuery(Modality.VENDA, budget_max_cents=50_000_000), _apartments(560_000, 900_000)
    )
    assert outcome.over_budget and [o.price_cents // 100 for o in outcome.offers] == [
        560_000, 900_000,
    ]  # fmt: skip
    assert "Acima do valor informado." in render.render_listings(outcome)


def test_budget_ties_break_by_bedrooms_then_code() -> None:
    a, b = _apartments(700_000, 700_000)
    two, four = replace(a, bedrooms=4), replace(b, bedrooms=2)
    outcome = search_listings(
        ListingQuery(Modality.VENDA, bedrooms_min=2, budget_max_cents=80_000_000), [two, four]
    )
    assert [o.property.bedrooms for o in outcome.offers] == [2, 4]


# --- Caução por modalidade (D053) ----------------------------------------------------------


def test_guarantee_is_a_rule_in_season_and_a_handoff_in_annual_rent() -> None:
    season = decide(ext(IntentKind.GUARANTEE), ConversationState(), today=TODAY)
    assert season.action is Action.ANSWER_RULE and season.reason is None
    mixed = decide(ext(IntentKind.GUARANTEE), ConversationState(), today=TODAY,
                   enabled=(Modality.TEMPORADA, Modality.LOCACAO_ANUAL))  # fmt: skip
    assert mixed.action is Action.ANSWER_RULE  # modalidade ainda indefinida e há temporada
    annual = decide(ext(IntentKind.GUARANTEE, modality="locacao_anual"), ConversationState(),
                    today=TODAY, enabled=(Modality.TEMPORADA, Modality.LOCACAO_ANUAL))  # fmt: skip
    assert annual.action is Action.HANDOFF and annual.reason is HandoffReason.GUARANTEE
    no_season = decide(ext(IntentKind.GUARANTEE), ConversationState(), today=TODAY, enabled=BOTH)
    assert no_season.action is Action.HANDOFF


async def test_guarantee_question_end_to_end_by_tenant() -> None:
    engine = ConversationEngine(FakeLLM())
    season = build_sample(2026)
    catalog = Catalog("0" * 64, season.properties, season.rates, season.blocks, season.rules)

    def ctx(modalities: tuple[Modality, ...], rules: Catalog) -> TurnContext:
        return TurnContext(
            today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=False, state=ConversationState(),
            history=[], new_text="Tem caução?", catalog=rules, data_fresh=True,
            modalities=modalities,
        )  # fmt: skip

    answered = await engine.run(ctx(DEFAULT_MODALITIES, catalog))
    assert answered.handoff is None
    assert answered.text == "Caução: R$ 1.000, devolvida após a vistoria"
    unknown = await engine.run(ctx(DEFAULT_MODALITIES, replace(catalog, rules={})))
    assert unknown.handoff is None and unknown.text == render.RULE_UNKNOWN  # D080
    assert unknown.state.pending_questions == ["regra: caução"]
    (rent,) = await _turns(["Tem caução? Aceitam fiador?"], (Modality.LOCACAO_ANUAL,))
    assert rent.handoff is not None and rent.handoff.reason == "guarantee"


# --- D079: aluguel nunca vira venda; modalidade sem imóvel não troca em silêncio ------------


@pytest.mark.parametrize(
    ("text", "enabled", "current", "expected"),
    [
        ("ola quais ão os imovei mais barato para alugar em bertioga?", BOTH, Modality.VENDA,
         Modality.LOCACAO_ANUAL),
        ("tem aluguel na riviera?", BOTH, None, Modality.LOCACAO_ANUAL),
        ("quero alugel de casa", BOTH, Modality.VENDA, Modality.LOCACAO_ANUAL),
        ("e pra locaçao?", BOTH, Modality.VENDA, Modality.LOCACAO_ANUAL),
        ("procuro locação", (Modality.VENDA,), None, Modality.LOCACAO_ANUAL),
        ("quero alugar uma casa", (Modality.TEMPORADA,), None, Modality.TEMPORADA),
        ("quero alugar por ano, pagando por mês", (Modality.TEMPORADA,), None,
         Modality.LOCACAO_ANUAL),
        ("alugar de 10/12 a 15/12", tuple(Modality), None, Modality.TEMPORADA),
        ("alugar no carnaval", tuple(Modality), Modality.VENDA, Modality.TEMPORADA),
        ("quero alugar", tuple(Modality), Modality.TEMPORADA, Modality.TEMPORADA),
        ("quero comprar ou alugar", BOTH, None, None),
        ("quero comprar casa", BOTH, None, None),
        ("qual o melhor lugar da praia?", BOTH, None, None),
        ("tem imóvel no local?", BOTH, None, None),
    ],
)  # fmt: skip
def test_rental_words_never_resolve_to_sale(
    text: str, enabled: tuple[Modality, ...], current: Modality | None, expected: Modality | None
) -> None:
    assert rental_in_text(text, enabled, current) is expected


def test_stocked_keeps_only_modalities_with_properties() -> None:
    everything = tuple(Modality)
    assert stocked(BOTH, [Modality.VENDA]) == (Modality.VENDA,)
    assert stocked(everything, [Modality.TEMPORADA]) == (Modality.TEMPORADA,)
    assert stocked(BOTH, []) == BOTH  # catálogo vazio: fica o cadastro


def test_switching_modality_drops_inherited_filters() -> None:
    sale = decide(ext(modality="venda", budget_max_brl=800_000, property_type="casa"),
                  ConversationState(), today=TODAY, enabled=BOTH)  # fmt: skip
    assert sale.state.slots.budget_max_cents == 80_000_000
    rent = decide(ext(modality="locacao_anual", sort_order="price_asc"), sale.state,
                  today=TODAY, enabled=BOTH)  # fmt: skip
    slots = rent.state.slots
    assert slots.modality is Modality.LOCACAO_ANUAL
    assert slots.budget_max_cents is None and slots.property_type is None
    assert slots.sort_order == "price_asc"  # o que veio nesta mensagem fica


async def test_engine_sale_then_rent_lists_rentals_not_sales() -> None:
    """Telegram (Rita Imóveis): depois de "até 800 mil" em venda, "mais barato para alugar"
    resolvia venda e listava imóveis à venda."""
    sale, rent = await _turns(
        ["quero comprar casa até 800 mil",
         "ola quais ão os imovei mais barato para alugar em bertioga?"], BOTH,
    )  # fmt: skip
    assert sale.state.slots.modality is Modality.VENDA
    assert rent.state.slots.modality is Modality.LOCACAO_ANUAL
    assert rent.state.slots.budget_max_cents is None
    assert "Aluguel: R$" in rent.text and "Valor de venda" not in rent.text


async def test_engine_rent_without_rentals_says_so_and_offers_broker() -> None:
    """Imobiliária só com imóveis de venda (ou só temporada): pedir locação diz que não há
    opções na base e oferece o corretor; nunca lista outra modalidade em silêncio."""
    _, rent = await _turns(
        ["quero comprar casa até 800 mil", "quais os mais baratos para alugar?"],
        (Modality.VENDA,),
    )  # fmt: skip
    assert "não temos opções de locação anual" in rent.text
    assert "corretor" in rent.text and "Valor de venda" not in rent.text
    assert rent.handoff is None


def test_cheapest_rent_ties_break_by_monthly_total() -> None:
    """D079 (Telegram, Demo Rodrigues): dois aluguéis de R$ 2.800 empatados; o de menor total
    mensal (aluguel + condomínio + IPTU) vem primeiro."""
    base = next(p for p in LISTINGS if p.offers(Modality.LOCACAO_ANUAL))
    pricey = replace(base, code="ZZ01", monthly_rent_cents=280_000, condo_fee_cents=90_000,
                     iptu_cents=20_000)  # fmt: skip
    cheap = replace(base, code="ZZ02", monthly_rent_cents=280_000, condo_fee_cents=30_000,
                    iptu_cents=10_000)  # fmt: skip
    outcome = search_listings(
        ListingQuery(Modality.LOCACAO_ANUAL, sort_order=SortOrder.PRICE_ASC), [pricey, cheap]
    )
    assert [o.property.code for o in outcome.offers] == ["ZZ02", "ZZ01"]


SEASON_ONLY = (Modality.TEMPORADA,)


@pytest.mark.parametrize(
    "text",
    [
        "Quero alugar uma casa por ano",
        "Alugar apartamento ao ano",
        "Preciso alugar anualmente",
        "aluguel de 1 ano",
        "quero alugar por um ano",
    ],
)
def test_rent_by_the_year_is_annual_even_in_a_season_only_agency(text: str) -> None:
    """D113 (imob-c27): "por ano" é locação anual; numa imobiliária só de temporada o motor
    diz que não trabalha com ela, em vez de pedir datas de temporada."""
    assert rental_in_text(text, SEASON_ONLY) is Modality.LOCACAO_ANUAL


@pytest.mark.parametrize("text", ["Quero alugar no ano novo", "alugar para o réveillon do ano"])
def test_new_year_is_still_season(text: str) -> None:
    assert rental_in_text(text, SEASON_ONLY) is Modality.TEMPORADA
