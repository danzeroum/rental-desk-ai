"""D056: perguntas laterais por temperatura (quente → corretor; fria → resposta curta; fora do
escopo → trava) e memória de sessão (lista vigente, janela de 6 códigos e imóvel em foco)."""

from __future__ import annotations

from datetime import date
from typing import Any

from structlog.testing import capture_logs

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.decision import Action, HandoffReason, decide
from app.domain.extraction import Extraction, IntentKind, SlotsUpdate
from app.domain.modality import Modality
from app.domain.state import ConversationState, focus, record_offer, resolve_reference
from app.importer.listing_sample import build_listing_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 4)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)
RULES = {"horário de atendimento": "segunda a sábado, das 9h às 18h"}
CAPTACAO = (
    "Se eu comprar uma casa ou apartamento com vocês, eu posso colocar para alugar futuramente "
    "com vocês?"
)


def ext(intent: IntentKind = IntentKind.SEARCH, refers_to: str | None = None) -> Extraction:
    return Extraction(intent=intent, slots_update=SlotsUpdate(), refers_to=refers_to)


class Chat:
    """Conversa de vários turnos no motor de verdade (FakeLLM), com o estado passando adiante."""

    def __init__(self, rules: dict[str, str] | None = None) -> None:
        data = build_listing_sample()
        self.catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks, rules or RULES)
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


# --- Janela de 6 códigos e resolução por posição/código -----------------------------------


def test_window_keeps_six_codes_of_the_last_two_searches() -> None:
    first = record_offer(ConversationState(), ["A1", "A2", "A3"])
    second = record_offer(first, ["B1", "B2", "B3"])
    assert second.last_offered == ["B1", "B2", "B3"]
    assert second.presented_listings == ["B1", "B2", "B3", "A1", "A2", "A3"]
    assert resolve_reference(second, "1") == "B1"  # posição: só a lista vigente
    assert resolve_reference(second, "A2") == "A2"  # código: também os 6 recentes
    third = record_offer(second, ["C1", "C2"])
    assert third.presented_listings == ["C1", "C2", "B1", "B2", "B3", "A1"]
    assert resolve_reference(third, "A2") is None  # saiu da janela
    assert resolve_reference(third, "3") is None  # só 2 na lista vigente


def test_focus_follows_citation_then_active_then_single_offer() -> None:
    state = record_offer(ConversationState(), ["A1", "A2", "A3"])
    assert focus(state, None) is None  # três na tela e nada citado: não adivinha
    focused = state.model_copy(update={"active_listing_code": "A2"})
    assert focus(focused, None) == "A2"  # "esse aí"
    assert focus(focused, "3") == "A3"
    single = record_offer(ConversationState(), ["Z9"])
    assert focus(single, None) == "Z9"
    moved = record_offer(focused, ["B1", "B2", "B3"])
    assert moved.active_listing_code == "A2"  # ainda na janela
    gone = record_offer(record_offer(moved, ["C1", "C2", "C3"]), ["D1", "D2", "D3"])
    assert gone.active_listing_code is None  # saiu da janela de 6


def test_unknown_reference_keeps_the_state_untouched() -> None:
    state = record_offer(ConversationState(), ["A1", "A2"]).model_copy(
        update={"active_listing_code": "A1"}
    )
    for refers_to in ("3", "ZZ999"):
        for intent in (IntentKind.VISIT, IntentKind.CHOOSE, IntentKind.ASK_ATTRIBUTE):
            decision = decide(ext(intent, refers_to), state, today=TODAY, enabled=BOTH)
            assert decision.action is Action.UNKNOWN_REFERENCE
            assert decision.state.last_offered == ["A1", "A2"]
            assert decision.state.active_listing_code == "A1"
    assert render.UNKNOWN_REFERENCE.startswith("Não localizei essa referência na conversa atual")


def test_lateral_questions_never_touch_lists_or_focus() -> None:
    state = record_offer(ConversationState(), ["A1", "A2"]).model_copy(
        update={"active_listing_code": "A2"}
    )
    for intent in (IntentKind.OUT_OF_SCOPE, IntentKind.INFO, IntentKind.COMMERCIAL):
        decision = decide(ext(intent), state, today=TODAY, enabled=BOTH)
        assert decision.state.last_offered == ["A1", "A2"]
        assert decision.state.presented_listings == ["A1", "A2"]
        assert decision.state.active_listing_code == "A2"
    hot = decide(ext(IntentKind.COMMERCIAL), state, today=TODAY, enabled=BOTH)
    assert (hot.action, hot.reason, hot.property_code) == (
        Action.HANDOFF, HandoffReason.COMMERCIAL, "A2",
    )  # fmt: skip
    cold = decide(ext(IntentKind.INFO), state, today=TODAY, enabled=BOTH)
    assert cold.action is Action.ANSWER_INFO and cold.reason is None


# --- Conversas de vários turnos ---------------------------------------------------------------


async def test_captacao_with_property_in_focus() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    asked = await chat.say("A primeira tem piscina?")
    focused = chat.state.active_listing_code
    assert asked.handoff is None and focused == chat.state.last_offered[0]
    result = await chat.say(CAPTACAO)
    assert result.handoff is not None and result.handoff.reason == "commercial_inquiry"
    assert result.handoff.summary["casa_escolhida"] == focused
    assert result.handoff.summary["active_listing_code"] == focused
    assert result.text == render.COMMERCIAL_HANDOFF
    assert chat.state.active_listing_code == focused and len(chat.state.last_offered) == 3


async def test_captacao_as_first_message_without_list() -> None:
    chat = Chat()
    result = await chat.say(CAPTACAO)
    assert result.handoff is not None and result.handoff.reason == "commercial_inquiry"
    assert result.handoff.summary["casa_escolhida"] is None
    assert result.handoff.summary["active_listing_code"] is None
    assert chat.state.slots.modality is None  # o "comprar" da pergunta não vira pedido


async def test_resume_after_fgts_and_rent_later_questions() -> None:
    chat = Chat()
    search = await chat.say("quero comprar casa")
    first = search.listing.offers[0].property.code if search.listing else None
    offered = list(chat.state.last_offered)
    fgts = await chat.say("aceita FGTS?")
    assert fgts.handoff is not None and fgts.handoff.reason == "proposal"
    later = await chat.say("posso alugar depois com vocês? quero investir")
    assert later.handoff is not None and later.handoff.reason == "commercial_inquiry"
    assert chat.state.last_offered == offered  # perguntas no meio não apagam a lista
    visit = await chat.say("quero agendar visita no primeiro")
    assert visit.handoff is not None and visit.handoff.reason == "visit"
    assert visit.handoff.summary["casa_escolhida"] == first
    assert chat.state.active_listing_code == first


async def test_out_of_scope_in_the_middle_keeps_memory() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    await chat.say("A segunda tem piscina?")
    before = (list(chat.state.last_offered), list(chat.state.presented_listings),
              chat.state.active_listing_code, chat.state.slots)  # fmt: skip
    candy = await chat.say("quero comprar sorvete de chocolate")
    assert candy.handoff is None and candy.text == render.out_of_scope(BOTH)
    after = (list(chat.state.last_offered), list(chat.state.presented_listings),
             chat.state.active_listing_code, chat.state.slots)  # fmt: skip
    assert after == before
    visit = await chat.say("quero agendar visita nesse")  # "esse" = imóvel em foco
    assert visit.handoff is not None and visit.handoff.summary["casa_escolhida"] == before[2]


async def test_unknown_code_or_position_gets_polite_fallback() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    snapshot = chat.state
    for text in ("quero agendar visita no AP0895-NOWX", "a LT99 tem piscina?"):
        result = await chat.say(text)
        assert result.handoff is None and result.text == render.UNKNOWN_REFERENCE
        assert chat.state == snapshot  # nada mudou


async def test_cold_institutional_question_answers_without_handoff() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    offered = list(chat.state.last_offered)
    hours = await chat.say("Qual o horário de atendimento de vocês?")
    assert hours.handoff is None
    assert hours.text.startswith("Horário de atendimento: segunda a sábado, das 9h às 18h.")
    assert chat.state.last_offered == offered
    unknown = await Chat(rules={}).say("qual o endereço da imobiliária?")
    assert unknown.handoff is None and unknown.text == render.INFO_FALLBACK


async def test_turn_telemetry_is_logged_without_client_text() -> None:
    chat = Chat()
    with capture_logs() as logs:
        await chat.say("quero comprar casa")
        await chat.say("A primeira tem piscina?")
        await chat.say(CAPTACAO)
        await chat.say("quero comprar sorvete de chocolate")
    turns: list[Any] = [e for e in logs if e["event"] == "turno_processado"]
    assert [t["intent_category"] for t in turns] == [
        "search", "search", "commercial_inquiry", "out_of_scope",
    ]  # fmt: skip
    assert [t["handoff_triggered"] for t in turns] == [False, False, True, False]
    assert [t["had_active_listing"] for t in turns] == [False, False, True, True]
    assert [t["modality_resolved"] for t in turns] == ["venda"] * 4
    assert all("sorvete" not in str(t) and "comprar" not in str(t) for t in turns)
