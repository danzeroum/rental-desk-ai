"""D055: "mais barato/mais caro" vira busca ordenada por preço; assunto fora do escopo
imobiliário tem resposta fixa, sem corretor; ordem sem valor informado documentada."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.catalog import PropertyType, SortOrder
from app.domain.decision import Action, decide
from app.domain.extraction import (
    Extraction,
    IntentKind,
    SlotsUpdate,
    ground_sort,
    sort_from_text,
)
from app.domain.listing import ListingQuery, search_listings
from app.domain.modality import Modality
from app.domain.pricing import Stay
from app.domain.search import SearchQuery, search
from app.domain.state import ConversationState, with_modality
from app.importer.listing_sample import build_listing_sample
from app.importer.sample import build_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext

TODAY = date(2026, 12, 4)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)
LISTINGS = build_listing_sample().properties


def ext(intent: IntentKind = IntentKind.SEARCH, **slots: object) -> Extraction:
    return Extraction(intent=intent, slots_update=SlotsUpdate.model_validate(slots))


@pytest.mark.parametrize(
    ("text", "order"),
    [
        ("Qual é o aluguel mais barato de casa?", SortOrder.PRICE_ASC),
        ("qual o menor valor?", SortOrder.PRICE_ASC),
        ("Tem algo mais em conta?", SortOrder.PRICE_ASC),
        ("Me mostra o apartamento mais caro", SortOrder.PRICE_DESC),
        ("o de maior valor", SortOrder.PRICE_DESC),
        ("Quero uma casa de 4 quartos", None),
    ],
)
def test_sort_from_client_words(text: str, order: SortOrder | None) -> None:
    assert sort_from_text(text) == order


def test_ground_sort_trusts_words_not_the_model() -> None:
    invented = ext(sort_order="price_desc")
    assert ground_sort(invented, "Quero uma casa de 4 quartos").slots_update.sort_order is None
    kept = ground_sort(invented, "qual tem o preço mais salgado?")  # fala de preço
    assert kept.slots_update.sort_order is SortOrder.PRICE_DESC
    cue = ground_sort(ext(), "qual o mais barato?")
    assert cue.slots_update.sort_order is SortOrder.PRICE_ASC
    wrong = ground_sort(ext(sort_order="price_desc"), "qual o mais barato?")
    assert wrong.slots_update.sort_order is SortOrder.PRICE_ASC  # as palavras do cliente valem


def test_listing_sorted_by_price_with_and_without_budget() -> None:
    rent = ListingQuery(Modality.LOCACAO_ANUAL, PropertyType.CASA, sort_order=SortOrder.PRICE_ASC)
    assert [o.price_cents // 100 for o in search_listings(rent, LISTINGS).offers] == [
        2_600, 3_200, 12_000,
    ]  # fmt: skip
    dear = replace(rent, sort_order=SortOrder.PRICE_DESC)
    assert [o.price_cents // 100 for o in search_listings(dear, LISTINGS).offers] == [
        12_000, 3_200, 2_600,
    ]  # fmt: skip
    capped = ListingQuery(Modality.VENDA, sort_order=SortOrder.PRICE_DESC,
                          budget_max_cents=90_000_000)  # fmt: skip
    prices = [o.price_cents // 100 for o in search_listings(capped, LISTINGS).offers]
    assert prices == [850_000, 690_000, 420_000]  # o teto (+10%) continua valendo


def test_no_budget_order_is_bedrooms_then_price_then_code() -> None:
    """Sem valor informado: quartos mais próximos do pedido, depois menor preço, depois código;
    sem quartos pedidos, só menor preço e código (D053/D055)."""
    plain = search_listings(ListingQuery(Modality.VENDA), LISTINGS)
    assert [o.price_cents // 100 for o in plain.offers] == [420_000, 690_000, 850_000]
    rooms = search_listings(ListingQuery(Modality.VENDA, bedrooms_min=3), LISTINGS)
    assert [(o.property.bedrooms, o.price_cents // 100) for o in rooms.offers] == [
        (3, 850_000), (3, 1_480_000), (4, 1_250_000),
    ]  # fmt: skip


def test_season_search_sorted_by_total() -> None:
    sample = build_sample(2026)
    query = SearchQuery(Stay(date(2026, 12, 10), date(2026, 12, 15)), 4,
                        sort_order=SortOrder.PRICE_ASC)  # fmt: skip
    cheap = search(query, sample.properties, sample.rates, sample.blocks, data_fresh=True)
    totals = [o.quote.total_cents for o in cheap.offers]
    assert totals == sorted(totals)
    dear = search(replace(query, sort_order=SortOrder.PRICE_DESC), sample.properties,
                  sample.rates, sample.blocks, data_fresh=True)  # fmt: skip
    assert [o.quote.total_cents for o in dear.offers] == sorted(
        (o.quote.total_cents for o in dear.offers), reverse=True
    )


def test_cheapest_question_without_property_is_a_search() -> None:
    rent = with_modality(ConversationState(), Modality.LOCACAO_ANUAL)
    question = ext(IntentKind.ASK_ATTRIBUTE, sort_order="price_asc", property_type="casa")
    decision = decide(question, rent, today=TODAY, enabled=BOTH)
    assert decision.action is Action.SEARCH  # não pede código nem passa ao corretor
    assert decision.state.slots.sort_order is SortOrder.PRICE_ASC
    unknown = decide(question, ConversationState(), today=TODAY, enabled=BOTH)
    # D064 (opção C): o tipo de imóvel é filtro útil; a busca sai já, com a modalidade implícita.
    assert unknown.action is Action.SEARCH and unknown.search_partial
    assert unknown.state.slots.sort_order is SortOrder.PRICE_ASC  # guardado para a busca
    then = decide(ext(modality="locacao_anual"), unknown.state, today=TODAY, enabled=BOTH)
    assert then.action is Action.SEARCH and not then.search_partial


def _ctx(text: str, state: ConversationState, modalities: tuple[Modality, ...]) -> TurnContext:
    data = build_listing_sample()
    return TurnContext(
        today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=state, history=[],
        new_text=text, catalog=Catalog("0" * 64, data.properties, data.rates, data.blocks),
        data_fresh=True, modalities=modalities,
    )  # fmt: skip


async def test_engine_cheapest_rent_end_to_end() -> None:
    rent = with_modality(ConversationState(), Modality.LOCACAO_ANUAL)
    result = await ConversationEngine(FakeLLM()).run(
        _ctx("Qual é o aluguel mais barato de casa?", rent, BOTH)
    )
    assert result.handoff is None and result.listing is not None
    assert [o.property.code for o in result.listing.offers] == ["LT08", "LT04", "LT06"]


async def test_out_of_scope_reply_does_not_touch_the_request() -> None:
    result = await ConversationEngine(FakeLLM()).run(
        _ctx("quero comprar sorvete de chocolate", ConversationState(), BOTH)
    )
    assert result.handoff is None and result.decision is not None
    assert result.decision.action is Action.OUT_OF_SCOPE
    assert result.state.slots.modality is None  # "comprar" não virou venda
    assert result.text == render.out_of_scope(BOTH)
    assert result.text.startswith("Por aqui eu atendo só assuntos de imóveis: locação anual e")
    assert "temporada" in render.out_of_scope(tuple(Modality))
