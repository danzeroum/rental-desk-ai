"""D060: visita/proposta citando um código do catálogo aprovado sem busca antes."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.modality import Modality
from app.domain.state import ConversationState, cite_from_catalog, record_offer
from app.importer.listing_sample import build_listing_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 4)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)


def catalog() -> Catalog:
    data = build_listing_sample()
    first = dataclasses.replace(data.properties[1], code="RITA1087")  # casa à venda
    return Catalog("0" * 64, [first, *data.properties[2:]], data.rates, data.blocks, {})


class Chat:
    def __init__(self) -> None:
        self.catalog = catalog()
        self.engine, self.state = ConversationEngine(FakeLLM()), ConversationState()

    async def say(self, text: str) -> TurnResult:
        ctx = TurnContext(
            today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=False, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=BOTH,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state = result.state
        return result


@pytest.mark.parametrize(
    "text",
    ["Quero agendar uma visita no RITA1087 amanhã às 10h", "quero agendar visita no rita1087",
     "tenho uma proposta para o RITA1087"],
)  # fmt: skip
async def test_catalog_code_without_search_opens_handoff_with_the_property(text: str) -> None:
    chat = Chat()
    result = await chat.say(text)
    assert result.handoff is not None and result.handoff.summary["casa_escolhida"] == "RITA1087"
    assert chat.state.active_listing_code == "RITA1087"
    prop = chat.catalog.property("RITA1087")
    assert prop is not None and prop.sale_price_cents is not None
    assert result.text.startswith(f"*{prop.title}* (RITA1087)")
    assert f"Valor de venda: {render.brl(prop.sale_price_cents)}" in result.text
    assert render.LEGAL_NOTICE in result.text and result.text.endswith(render.HANDOFF)


async def test_follow_up_question_uses_the_cited_property() -> None:
    chat = Chat()
    await chat.say("quero agendar visita no RITA1087")
    answer = await chat.say("tem piscina?")
    assert answer.decision is not None and answer.decision.property_code == "RITA1087"


async def test_code_missing_from_the_catalog_is_still_unknown() -> None:
    chat = Chat()
    result = await chat.say("Quero agendar uma visita no RITA9999 amanhã às 10h")
    assert result.handoff is None and result.text == render.UNKNOWN_REFERENCE
    assert chat.state == ConversationState()


async def test_property_outside_the_enabled_modalities_is_unknown() -> None:
    chat = Chat()
    season_only = dataclasses.replace(
        chat.catalog.properties[0], code="TEMP01", modalities=(Modality.TEMPORADA,)
    )
    chat.catalog = Catalog("0" * 64, [season_only], [], [], {})
    result = await chat.say("quero agendar visita no TEMP01")
    assert result.handoff is None and result.text == render.UNKNOWN_REFERENCE


async def test_code_already_in_the_conversation_has_no_extra_card() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    code = chat.state.last_offered[0]
    result = await chat.say(f"quero agendar visita no {code}")
    assert result.handoff is not None and result.text == render.HANDOFF


def test_cite_keeps_current_list_and_window_limit() -> None:
    state = record_offer(ConversationState(), ["A1", "A2", "A3"])
    state = record_offer(state, ["B1", "B2", "B3"]).model_copy(update={"active_listing_code": "A3"})
    cited = cite_from_catalog(state, "Z9")
    assert cited.last_offered == ["B1", "B2", "B3"]
    assert cited.presented_listings == ["Z9", "B1", "B2", "B3", "A1", "A2"]
    assert cited.active_listing_code is None  # A3 saiu da janela


def test_brief_has_season_line_without_numbers() -> None:
    prop = dataclasses.replace(
        catalog().properties[0], modalities=(Modality.TEMPORADA, Modality.VENDA)
    )
    text = render.render_brief(prop, (Modality.TEMPORADA, Modality.VENDA))
    assert render.SEASON_PRICE_LINE in text and "Valor de venda" in text
