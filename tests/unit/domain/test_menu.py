"""D064: cardápio numérico determinístico — navegação sem IA, preservação de contexto
e configuração por imobiliária."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain import render
from app.domain.institutional import InstitutionalProfile
from app.domain.menu import (
    MENU_ITEMS,
    choice_by_digit,
    is_menu_command,
    options_for,
)
from app.domain.modality import Modality
from app.domain.state import ConversationState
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
        menu_config: dict[str, Any] | None = None,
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
        self.menu_config = menu_config

    async def say(self, text: str) -> TurnResult:
        ctx = TurnContext(
            today=TODAY, tenant_name="Rita Imóveis", assistant_name="Lia", tone="formal",
            privacy_url="https://x/privacidade/rita", first_response=self.first,
            state=self.state, history=[], new_text=text, catalog=self.catalog,
            data_fresh=True, modalities=self.modalities,
            institutional_profile=self.profile, menu_config=self.menu_config,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state, self.first = result.state, False
        return result


# --- Apresentações e comandos ---------------------------------------------------------


async def test_menu_command_shows_the_five_default_options() -> None:
    chat = Chat()
    result = await chat.say("menu")
    assert chat.llm.count == 0
    for option in MENU_ITEMS:
        assert option.line() in result.text
    assert "Como posso te ajudar?" in result.text
    assert result.text.count("Olá!") <= 1  # D079: só a apresentação cumprimenta
    assert result.state.menu_presented and result.menu_presented


async def test_is_menu_command_accepts_only_the_word() -> None:
    assert is_menu_command("menu") and is_menu_command("Menu!") and is_menu_command("MENU.")
    assert not is_menu_command("me passa o menu de fotos")
    assert not is_menu_command(None)


async def test_digit_before_the_menu_does_not_open_it() -> None:
    # Sem menu mostrado, "2" segue o fluxo normal (extração pela IA), sem abrir cardápio.
    chat = Chat()
    before = chat.llm.count
    result = await chat.say("2")
    assert chat.llm.count > before
    assert not result.menu_presented and result.menu_choice is None
    assert result.state.last_offered == [] and result.state.active_listing_code is None


async def test_menu_navigation_never_calls_the_llm() -> None:
    chat = Chat()
    await chat.say("menu")
    calls_after_menu = chat.llm.count
    for digit, expected in [
        ("1", render.MENU_SEARCH_HINT),
        ("3", render.MENU_DETAILS_ASK),
    ]:
        result = await chat.say(digit)
        assert chat.llm.count == calls_after_menu
        assert result.text == expected
        assert result.menu_choice == digit


# --- Opção 9: informações da imobiliária -----------------------------------------------


async def test_info_option_reads_the_registered_profile() -> None:
    chat = Chat(institutional_profile=PROFILE)
    await chat.say("menu")
    result = await chat.say("9")
    assert "Endereço: Av. das Praias, 100 - Bertioga - SP." in result.text
    assert "Telefone: (13) 3333-4444." in result.text
    assert result.telemetry_intent == "menu_info"


async def test_info_option_without_registration_confirms_with_team() -> None:
    chat = Chat()
    await chat.say("menu")
    result = await chat.say("9")
    assert result.text == render.INFO_FALLBACK


# --- Preservação de contexto (o pedido nunca se perde) ---------------------------------


async def test_human_option_passes_to_broker_keeping_context() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    offered = list(chat.state.last_offered)
    focus = chat.state.active_listing_code
    await chat.say("menu")
    result = await chat.say("4")
    assert result.handoff is not None
    assert result.state.last_offered == offered
    assert result.state.active_listing_code == focus
    assert result.menu_choice == "4"


async def test_options_option_remembers_previous_search() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    codes = list(chat.state.last_offered)
    await chat.say("menu")
    result = await chat.say("2")
    assert "Estas foram as últimas opções que mostrei:" in result.text
    for code in codes[:3]:
        assert code in result.text


async def test_options_option_when_nothing_was_shown() -> None:
    chat = Chat()
    await chat.say("menu")
    result = await chat.say("2")
    assert result.text == render.REMEMBERED_NONE


# --- Dígito inválido: reexibe o cardápio e não interpreta nada ------------------------


async def test_invalid_digit_redoes_the_menu_without_losing_context() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    offered = list(chat.state.last_offered)
    await chat.say("menu")
    result = await chat.say("7")
    assert "Desculpa, essa opção não existe." in result.text
    assert "buscar imóveis" in result.text.lower()
    assert result.state.last_offered == offered
    assert result.menu_fallback and result.menu_presented
    # O cardápio continua funcionando depois do toque errado.
    ok = await chat.say("1")
    assert ok.text == render.MENU_SEARCH_HINT


# --- Configuração por imobiliária -----------------------------------------------------


def test_options_for_defaults_when_unconfigured() -> None:
    assert options_for(None) == MENU_ITEMS
    assert options_for({}) == MENU_ITEMS
    assert options_for({"numbers": []}) == MENU_ITEMS


def test_options_for_applies_custom_numbers_labels_order() -> None:
    config = {"numbers": [9, 1], "labels": {"9": "Falar com a equipe"}}
    options = options_for(config)
    assert [o.number for o in options] == [9, 1]
    assert options[0].label == "Falar com a equipe"
    assert options[1].label == "Buscar imóveis"


def test_options_for_ignores_unknown_numbers() -> None:
    config = {"numbers": [77, "1"], "labels": {}}
    assert [o.number for o in options_for(config)] == [1]


async def test_customized_menu_reflects_in_conversation() -> None:
    chat = Chat(menu_config={"numbers": [9], "labels": {"9": "Atendimento humano"}})
    result = await chat.say("menu")
    assert "9. Atendimento humano" in result.text
    assert "1. Buscar imóveis" not in result.text


# --- Escolha por dígito (função pura) --------------------------------------------------


def test_choice_by_digit_valid_and_invalid() -> None:
    assert choice_by_digit("9", MENU_ITEMS) is MENU_ITEMS[-1]
    assert choice_by_digit(" 1 ", MENU_ITEMS) is MENU_ITEMS[0]
    assert choice_by_digit("7", MENU_ITEMS) is None
    assert choice_by_digit("abc", MENU_ITEMS) is None
    assert choice_by_digit(None, MENU_ITEMS) is None
