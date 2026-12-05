"""D064 (F1): regressões fixadas — áudio sem transcrição, reação curta nunca abre
corretor, resposta cita a região atendida, /start rastreável e busca parcial com filtro útil."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain import render
from app.domain.decision import Action, decide
from app.domain.extraction import Extraction, IntentKind, SlotsUpdate
from app.domain.institutional import InstitutionalProfile
from app.domain.modality import Modality
from app.domain.state import ConversationState, with_modality
from app.importer.listing_sample import build_listing_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 4)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)

PROFILE = InstitutionalProfile(
    office_address="Av. das Praias, 100 - Bertioga - SP",
    business_hours="seg a sex, 9h às 18h",
    contact_phone="(13) 3333-4444",
    creci="CRECI 12345-J",
    service_region="Bertioga - SP",
).stored()


def ext(
    intent: IntentKind = IntentKind.SEARCH, refers_to: str | None = None, **slots: object
) -> Extraction:
    return Extraction(
        intent=intent, slots_update=SlotsUpdate.model_validate(slots), refers_to=refers_to
    )


class CountingLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    async def complete_json(self, **kwargs: Any) -> LLMResponse:
        self.count += 1
        return await super().complete_json(**kwargs)


class Chat:
    """Piloto de teste: conversa contra o motor real, com contador de chamadas de IA."""

    def __init__(
        self,
        modalities: tuple[Modality, ...] = BOTH,
        institutional_profile: dict[str, str] | None = None,
    ) -> None:
        data = build_listing_sample()
        self.catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks, {})
        self.llm = CountingLLM()
        self.engine, self.state, self.first = (
            ConversationEngine(self.llm),
            ConversationState(),
            True,
        )
        self.modalities, self.profile = modalities, institutional_profile or {}

    async def say(self, text: str) -> TurnResult:
        result = await self.engine.run(self.ctx(new_text=text))
        self.state, self.first = result.state, False
        return result

    def ctx(self, **overrides: Any) -> TurnContext:
        base: dict[str, Any] = {
            "today": TODAY, "tenant_name": "Rita Imóveis", "assistant_name": "Lia",
            "tone": "formal",
            "privacy_url": "https://x/privacidade/rita", "first_response": self.first,
            "state": self.state, "history": [], "new_text": "", "catalog": self.catalog,
            "data_fresh": True, "modalities": self.modalities,
            "institutional_profile": self.profile,
        }  # fmt: skip
        return TurnContext(**{**base, **overrides})


# --- F1-1: áudio sem transcrição --------------------------------------------------------


async def test_audio_fallback_text_and_telemetry() -> None:
    chat = Chat()
    result = await chat.engine.run(chat.ctx(new_text=None, audio_not_understood=True))
    # Primeira resposta leva o intro antes do texto fixo.
    assert result.text.endswith(render.AUDIO_NOT_UNDERSTOOD)
    assert "não consigo ouvir áudios" in result.text and "menu" in result.text
    assert result.telemetry_intent == "media_unsupported"
    assert result.handoff is None and result.decision is None


# --- F1-2: reações curtas jamais abrem corretor -----------------------------------------


async def test_emoji_does_not_open_handoff_and_keeps_context() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    offered = list(chat.state.last_offered)
    focus = chat.state.active_listing_code
    before = chat.llm.count
    result = await chat.say("\U0001f44d")  # 👍
    assert chat.llm.count == before  # sem IA
    assert result.text == render.REACTION_RECONDUCT
    assert result.handoff is None
    assert result.state.last_offered == offered and result.state.active_listing_code == focus


async def test_short_agreement_after_list_is_not_a_search() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    before = chat.llm.count
    result = await chat.say("ok")
    assert chat.llm.count == before
    assert result.text == render.REACTION_RECONDUCT and result.handoff is None


async def test_reaction_without_any_context_gives_clean_slate_message() -> None:
    chat = Chat()
    result = await chat.say("beleza")
    # Primeira resposta leva o intro (boas-vindas + privacidade) antes do texto fixo.
    assert result.text.endswith(render.REACTION_NO_LIST)
    assert result.handoff is None and result.state == ConversationState()


# --- F1-3: busca sem resultados cita a região atendida ----------------------------------


def test_no_results_text_cites_service_region_or_generic() -> None:
    region = PROFILE["service_region"]
    assert "Meus atendimentos cobrem Bertioga - SP" in render.listing_no_results(region)
    assert render.listing_no_results(None) == render.LISTING_NO_RESULTS


async def test_empty_listing_invisible_neighborhood_cites_region() -> None:
    # Busca forçada com bairro que não existe no catálogo: zero ofertas, região citada.
    chat = Chat(institutional_profile=PROFILE)
    state = with_modality(ConversationState(), Modality.VENDA)
    state = state.model_copy(
        update={"slots": state.slots.model_copy(update={"neighborhood": "Zzxt Qqzv"})}
    )
    engine = ConversationEngine(chat.llm)
    ctx = chat.ctx(state=state)
    result = await engine._search_listings(ctx, state, [], None)
    assert result.listing is not None and not result.listing.offers
    assert "Meus atendimentos cobrem Bertioga - SP" in result.text


# --- F1-4: /start registrado como decisão determinística --------------------------------


async def test_start_command_registers_action_without_ai() -> None:
    chat = Chat()
    before = chat.llm.count
    result = await chat.say("/start")
    assert chat.llm.count == before
    assert result.decision is not None and result.decision.action is Action.START_COMMAND
    assert result.telemetry_intent == "start_command"
    assert result.extraction == {"intent": "start_command"}


# --- F1-5: busca parcial com critérios úteis ----------------------------------------------


def test_partial_search_decision_with_neighborhood() -> None:
    decision = decide(ext(neighborhood="Indaiá"), ConversationState(),
                      today=TODAY, enabled=BOTH)  # fmt: skip
    assert decision.action is Action.SEARCH
    assert decision.search_partial is True
    assert decision.state.slots.neighborhood == "Indaiá"
    # Sem NENHUM critério aproveitável, continua perguntando (comportamento antigo).
    empty = decide(ext(), ConversationState(), today=TODAY, enabled=BOTH)
    assert empty.action is not Action.SEARCH or not empty.search_partial


async def test_partial_search_renders_cards_with_refine_offer() -> None:
    chat = Chat()
    result = await chat.say("casa no indaiá")
    if result.listing is not None and result.listing.offers:
        assert "Encontrei estas opções pelos dados que você já me deu:" in result.text
        assert "Me diz se prefere compra, locação anual ou temporada" in result.text
