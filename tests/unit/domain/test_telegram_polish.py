"""D062: fotos/link do imóvel em foco sem IA, `/start` do Telegram sem IA e sem mexer no
pedido."""

from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any

import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain import render
from app.domain.extraction import (
    IntentKind,
    ordinal_in_text,
    photos_extraction,
    photos_request,
    strip_start_command,
)
from app.domain.modality import Modality
from app.domain.state import ConversationState
from app.importer.listing_sample import build_listing_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 4)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)


class CountingLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    async def complete_json(self, **kwargs: Any) -> LLMResponse:
        self.count += 1
        return await super().complete_json(**kwargs)


class Chat:
    def __init__(self, catalog: Catalog | None = None) -> None:
        data = build_listing_sample()
        self.catalog = catalog or Catalog("0" * 64, data.properties, data.rates, data.blocks, {})
        self.llm = CountingLLM()
        self.engine, self.state, self.first = (
            ConversationEngine(self.llm),
            ConversationState(),
            True,
        )

    async def say(self, text: str) -> TurnResult:
        ctx = TurnContext(
            today=TODAY, tenant_name="Rita Imóveis", assistant_name="Lia", tone="formal",
            privacy_url="https://x/privacidade/rita", first_response=self.first,
            state=self.state, history=[], new_text=text, catalog=self.catalog,
            data_fresh=True, modalities=BOTH,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state, self.first = result.state, False
        return result


# --- Fotos / link -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [("me passa o link dele", True), ("tem fotos?", True), ("manda as fotos do segundo", True),
     ("quero comprar casa com fotos", False), ("qual o link do site de vocês? endereço?", False),
     ("tem piscina?", False)],
)  # fmt: skip
def test_photos_request(text: str, expected: bool) -> None:
    assert photos_request(text) is expected


def test_photos_extraction_resolves_code_or_position() -> None:
    by_position = photos_extraction("manda as fotos do segundo")
    assert by_position is not None and by_position.refers_to == "2"
    assert by_position.intent is IntentKind.ASK_ATTRIBUTE
    by_code = photos_extraction("fotos do RITA1087")
    assert by_code is not None and by_code.refers_to == "RITA1087"
    focus = photos_extraction("me passa o link dele")
    assert focus is not None and focus.refers_to is None
    assert ordinal_in_text("a terceira opção") == "3" and ordinal_in_text("oi") is None


async def test_link_of_the_property_in_focus_without_ai() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    await chat.say("A primeira tem piscina?")
    focused = chat.state.active_listing_code
    prop = chat.catalog.property(focused or "")
    assert prop is not None and prop.photos_url
    before = chat.llm.count
    result = await chat.say("me passa o link dele")
    assert chat.llm.count == before  # sem IA
    photos = f"Fotos de *{prop.title} ({prop.code})*: {prop.photos_url}"
    assert result.text == f"{photos}\n\n{render.PROPERTY_NEXT_STEP}"  # D111
    assert result.handoff is None and chat.state.active_listing_code == focused
    second = chat.catalog.property(chat.state.last_offered[1])
    assert second is not None
    by_position = await chat.say("tem fotos do segundo?")
    assert by_position.text.startswith(
        f"Fotos de *{second.title} ({second.code})*: {second.photos_url}"
    )
    assert chat.llm.count == before


async def test_without_photos_link_the_broker_confirms() -> None:
    data = build_listing_sample()
    no_photos = [dataclasses.replace(p, photos_url=None) for p in data.properties]
    chat = Chat(Catalog("0" * 64, no_photos, data.rates, data.blocks, {}))
    await chat.say("quero comprar casa")
    code = chat.state.last_offered[0]
    result = await chat.say("tem fotos do primeiro?")
    assert result.text == render.ATTRIBUTE_UNKNOWN
    assert f"{code}: fotos" in chat.state.pending_questions


async def test_photos_of_catalog_code_without_search() -> None:
    chat = Chat()
    prop = chat.catalog.properties[0]
    result = await chat.say(f"fotos do {prop.code.lower()}")
    assert str(prop.photos_url) in result.text and chat.llm.count == 0


async def test_long_message_with_photos_goes_to_the_ai() -> None:
    chat = Chat()
    await chat.say(
        "quero ver fotos de casas com piscina e três quartos perto da praia em Bertioga por favor"
    )
    assert chat.llm.count >= 1


# --- /start -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "rest", "started"),
    [("/start", "", True), ("/start abc", "", True), ("/start@rita_bot", "", True),
     ("/start\nquero comprar casa", "quero comprar casa", True),
     ("quero comprar casa", "quero comprar casa", False),
     ("o /start não é comando aqui", "o /start não é comando aqui", False)],
)  # fmt: skip
def test_strip_start_command(text: str, rest: str, started: bool) -> None:
    assert strip_start_command(text) == (rest, started)


async def test_start_welcomes_with_privacy_notice_without_ai() -> None:
    chat = Chat()
    first = await chat.say("/start")
    assert chat.llm.count == 0 and chat.state == ConversationState()
    assert first.text == (
        f"{render.intro('Lia', 'Rita Imóveis', 'https://x/privacidade/rita')}\n\n"
        f"{render.START_WELCOME}"
    )
    # C05/D064: o /start sem LLM fica registrado como ação rastreável.
    assert first.handoff is None
    assert first.decision is not None and first.decision.action.value == "start_command"
    again = await chat.say("/start")
    assert again.text == render.START_AGAIN and chat.llm.count == 0


async def test_start_and_question_in_the_same_batch_answers_only_the_question() -> None:
    chat = Chat()
    result = await chat.say("/start\nquero comprar casa")
    assert result.listing is not None and result.listing.offers
    assert chat.state.slots.modality is Modality.VENDA
    assert result.extraction is not None and result.extraction["intent"] == "search"
    assert "/start" not in str(chat.llm.calls)  # a IA só viu a pergunta
