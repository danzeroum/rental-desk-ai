"""Modalidades (D052): temporada, locação anual e venda, resolvidas pelo código."""

from __future__ import annotations

from datetime import date

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.catalog import PropertyType, parse_property_type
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
    decision = decide(ext(property_type="casa", bedrooms_min=4), ConversationState(),
                      today=TODAY, enabled=BOTH)  # fmt: skip
    assert decision.action is Action.ASK and decision.missing == ("modality",)
    assert decision.state.slots.bedrooms_min == 4  # o pedido não se perde
    asked = decide(ext(IntentKind.ASK_ATTRIBUTE, required=["piscina"]), ConversationState(),
                   today=TODAY, enabled=BOTH)  # fmt: skip
    assert asked.action is Action.ASK and asked.missing == ("modality",)
    answer = decide(ext(modality="venda"), decision.state, today=TODAY, enabled=BOTH)
    assert answer.action is Action.SEARCH and answer.state.slots.modality is Modality.VENDA


@pytest.mark.parametrize("modality", [Modality.VENDA, Modality.LOCACAO_ANUAL])
def test_sale_and_rent_search_right_away_without_dates(modality: Modality) -> None:
    decision = decide(ext(modality=str(modality)), ConversationState(), today=TODAY, enabled=BOTH)
    assert decision.action is Action.SEARCH and decision.missing == ()
    assert decision.state.slots.check_in is None and decision.state.slots.guests is None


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
    assert "não trabalhamos com aluguel por temporada" in text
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
    assert "não trabalhamos com aluguel por temporada" in refused.text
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
    assert result.handoff is not None and result.handoff.reason in {"proposal", "visit"}
    assert result.text.startswith("Vou passar sua conversa para um corretor")
