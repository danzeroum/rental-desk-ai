"""Contato de retorno na passagem (D083): canais sem retorno pela conversa (site, Telegram)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain import callback, notices, render
from app.domain.messages import rate_limit_notice
from app.domain.state import ConversationState
from app.workers.engine import TurnContext, TurnResult
from tests.unit.domain.test_d080 import TODAY, Chat, extraction


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("(11) 98888-7777", "+5511988887777"),
        ("meu zap é 11988887777", "+5511988887777"),
        ("+55 13 99123-4567 pode chamar", "+5513991234567"),
        ("fixo: (13) 3333-0000", "+551333330000"),
        ("+1 415 555 0100", "+14155550100"),
    ],
)
def test_find_phone(text: str, expected: str) -> None:
    assert callback.find_phone(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "123.456.789-09",  # CPF não vira telefone
        "até R$ 1.250.000,00",
        "de 10/01 a 14/01 para 4 pessoas",
        "98888-7777",  # sem DDD
        "quero falar com um corretor",
    ],
)
def test_find_phone_ignores_what_is_not_a_phone(text: str) -> None:
    assert callback.find_phone(text) is None


def test_phone_attempt_and_decline() -> None:
    assert callback.looks_like_phone_attempt("98888-7777")
    assert not callback.looks_like_phone_attempt("quero 3 quartos")
    assert callback.declines("Prefiro não passar meu número")
    assert callback.declines("não tenho WhatsApp")
    assert not callback.declines("quero sim")


def test_channels_without_return_here() -> None:
    assert callback.returns_here("whatsapp") and callback.returns_here(None)
    assert not callback.returns_here("web") and not callback.returns_here("telegram")


PROMISES = [
    render.HANDOFF, render.COMMERCIAL_HANDOFF, render.CLARIFICATION_HANDOFF,
    render.clarification_handoff("amanhã a partir das 9h"), render.HANDOFF_FOLLOW_UP,
    render.ERASURE_REQUEST, render.pending_status(True, []),
    notices.HANDOFF_OUT_OF_HOURS.format(when="amanhã a partir das 9h"), notices.GUEST_WAITING,
    rate_limit_notice(600),
]  # fmt: skip


@pytest.mark.parametrize("text", PROMISES)
def test_no_handoff_text_promises_return_here(text: str) -> None:
    assert "por aqui" in text  # o texto do WhatsApp continua igual
    plain = callback.without_return_here(text)
    assert "por aqui" not in plain and plain.strip() and plain.endswith((".", "!"))
    assert callback.without_return_here(plain) == plain  # idempotente


async def _turn(chat: Chat, text: str, **ctx: object) -> TurnResult:
    context = TurnContext(
        today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=chat.state, history=[],
        new_text=text, catalog=chat.catalog, data_fresh=True, modalities=chat.modalities,
    )  # fmt: skip
    result = await chat.engine.run(replace(context, **ctx))  # type: ignore[arg-type]
    chat.state = result.state
    return result


async def test_site_handoff_asks_for_a_contact_and_reads_it_without_ai() -> None:
    chat = Chat([extraction("human")])
    asked = await _turn(chat, "quero falar com um corretor", returns_here=False)
    assert asked.handoff is not None and "por aqui" not in asked.text
    assert asked.text.endswith(render.CALLBACK_REQUEST) and chat.state.callback_requested
    got = await _turn(chat, "pode ser (11) 98888-7777", returns_here=False)
    assert got.text == render.CALLBACK_THANKS and got.callback_phone == "+5511988887777"
    assert got.llm_calls == [] and got.handoff is None and not chat.state.callback_requested


async def test_whatsapp_handoff_is_unchanged() -> None:
    chat = Chat([extraction("human")])
    result = await _turn(chat, "quero falar com um corretor")
    assert result.text == render.HANDOFF and not result.state.callback_requested


async def test_decline_invalid_and_other_messages() -> None:
    waiting = ConversationState(callback_requested=True)
    chat = Chat([])
    chat.state = waiting
    invalid = await _turn(chat, "98888-7777", returns_here=False)
    assert invalid.text == render.CALLBACK_INVALID and chat.state.callback_requested
    declined = await _turn(
        chat, "prefiro não passar", returns_here=False,
        institutional_profile={"contact_phone": "(13) 3333-0000"},
    )  # fmt: skip
    assert declined.text.startswith(render.CALLBACK_DECLINED)
    assert "(13) 3333-0000" in declined.text and not chat.state.callback_requested
    question = Chat([extraction("search")])
    question.state = waiting
    other = await _turn(question, "e tem com piscina?", returns_here=False)
    assert other.callback_phone is None and other.llm_calls  # segue o atendimento normal
    assert question.state.callback_requested  # o pedido continua de pé


async def test_known_contact_is_not_asked_again() -> None:
    chat = Chat([extraction("human")])
    result = await _turn(
        chat, "quero falar com um corretor", returns_here=False, callback_known=True
    )
    assert result.text.endswith(render.CALLBACK_KNOWN) and not chat.state.callback_requested


async def test_other_language_handoff_asks_in_both_languages() -> None:
    chat = Chat([extraction("search")])
    result = await _turn(chat, "Hello, do you have a house to rent please?", returns_here=False)
    assert result.handoff is not None and result.handoff.reason == "other_language"
    assert render.CALLBACK_REQUEST in result.text and render.CALLBACK_REQUEST_EN in result.text
