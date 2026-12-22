"""Bairro na busca de temporada (D079): filtro estrito, aviso sem opções no bairro e sinônimos."""

from __future__ import annotations

from datetime import date

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.extraction import Extraction, IntentKind, SlotsUpdate, ground_central
from app.domain.places import neighborhood_terms
from app.domain.pricing import Stay
from app.domain.search import SearchQuery, search
from app.domain.state import ConversationState, Slots
from app.importer.sample import build_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext

TODAY = date(2026, 12, 4)
DATA = build_sample(2026)
STAY = Stay(date(2027, 2, 20), date(2027, 2, 25))


@pytest.mark.parametrize(
    ("text", "terms"),
    [("região central", ["centro"]), ("Área central", ["centro"]), ("centro", ["centro"]),
     ("Riviera ou Maitinga", ["riviera", "maitinga"]), ("Bertioga", [])],
)  # fmt: skip
def test_neighborhood_synonyms(text: str, terms: list[str]) -> None:
    assert neighborhood_terms(text) == terms


def test_season_search_filters_strictly_by_neighborhood() -> None:
    query = SearchQuery(stay=STAY, guests=4, neighborhoods=("modulo 1",))
    outcome = search(query, DATA.properties, DATA.rates, DATA.blocks, data_fresh=True)
    assert [o.property.code for o in outcome.offers] == ["CASA01"]  # não "Módulo 10/12/15"
    everywhere = search(
        SearchQuery(stay=STAY, guests=4), DATA.properties, DATA.rates, DATA.blocks,
        data_fresh=True,
    )  # fmt: skip
    assert len(everywhere.offers) > 1


def test_none_in_neighborhood_text() -> None:
    text = render.none_in_neighborhood("Riviera", ["Centro", "Indaiá"])
    assert text.startswith("Não encontrei opções disponíveis em Riviera para esse pedido.")
    assert "tenho opções em Centro e Indaiá" in text and "corretor" in text
    assert "corretor" in render.none_in_neighborhood("Riviera", [])


async def test_engine_warns_instead_of_listing_another_neighborhood() -> None:
    """Busca pela Riviera sem casa lá não lista o Centro calado: avisa, cita os bairros com
    opção (do catálogo) e oferece o corretor; o bairro sai do estado para "pode ser outro"."""
    slots = Slots(check_in=STAY.check_in, check_out=STAY.check_out, guests=4)
    state = ConversationState(slots=slots)
    ctx = TurnContext(
        today=TODAY, tenant_name="Imobiliária Teste", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=state, history=[],
        new_text="tem casa na Riviera?",
        catalog=Catalog("0" * 64, DATA.properties, DATA.rates, DATA.blocks), data_fresh=True,
    )  # fmt: skip
    engine = ConversationEngine(FakeLLM())
    asked = await engine.run(ctx)
    assert "disponíveis em Riviera para esse pedido" in asked.text  # D080: com o tipo pedido
    # D101: bairros com forma de "Módulo NN"/código interno não são citados ao cliente;
    # ficam só as saídas genéricas (datas/corretor).
    assert "Módulo" not in asked.text and asked.search is None and asked.handoff is None
    assert asked.state.slots.neighborhood is None


def test_central_region_in_text_becomes_centro() -> None:
    extraction = Extraction(intent=IntentKind.SEARCH, slots_update=SlotsUpdate(neighborhood=None))
    grounded = ground_central(extraction, "e na região central, para 6 pessoas?")
    assert grounded.slots_update.neighborhood == "Centro"
    assert ground_central(extraction, "perto da praia").slots_update.neighborhood is None
