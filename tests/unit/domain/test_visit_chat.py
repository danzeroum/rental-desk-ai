"""Agenda de visitas na conversa (D085, etapa 3): escolha do cliente lida sem IA, oferta,
pré-agendamento, outro horário e desmarcação, com a agenda em memória."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.core.config import TIMEZONE
from app.domain import render
from app.domain.state import ConversationState
from app.domain.visit_chat import (
    MemoryAgenda,
    Pick,
    long_label,
    read_choice,
    slot_label,
    wants_to_cancel,
)
from app.workers.engine import TurnContext, TurnResult
from tests.unit.domain.test_d080 import BOTH, Chat, extraction

TODAY = date(2026, 12, 9)  # quarta
NOW = datetime(2026, 12, 9, 8, 0, tzinfo=TIMEZONE)
THU_10 = datetime(2026, 12, 10, 10, 0, tzinfo=TIMEZONE)
FRI_15 = datetime(2026, 12, 11, 15, 0, tzinfo=TIMEZONE)
MON_9 = datetime(2026, 12, 14, 9, 0, tzinfo=TIMEZONE)
OFFERED = [THU_10, FRI_15, MON_9]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2", FRI_15), ("opção 3", MON_9), ("a 1", THU_10), ("pode ser a segunda", FRI_15),
        ("a terceira opção", MON_9), ("sexta", FRI_15), ("na quinta às 10h", THU_10),
        ("pode ser segunda-feira", MON_9), ("amanhã", THU_10), ("dia 11", FRI_15),
        ("14/12", MON_9), ("às 15h", FRI_15), ("a de sexta", FRI_15), ("Quinta de manhã", THU_10),
    ],
)  # fmt: skip
def test_reads_the_chosen_slot(text: str, expected: datetime) -> None:
    choice = read_choice(text, OFFERED, TODAY)
    assert choice.pick is Pick.CHOSEN and choice.start == expected


def test_segunda_is_the_day_when_a_monday_was_offered_and_option_otherwise() -> None:
    assert read_choice("segunda", OFFERED, TODAY).start == MON_9  # há segunda na oferta
    assert read_choice("pode ser na segunda", OFFERED, TODAY).start == MON_9
    without_monday = [THU_10, FRI_15, FRI_15 + timedelta(days=7)]
    assert read_choice("a segunda", without_monday, TODAY).start == FRI_15
    assert read_choice("segunda opção", OFFERED, TODAY).start == FRI_15  # "opção" decide


@pytest.mark.parametrize(
    ("text", "pick"),
    [
        ("4", Pick.UNCLEAR),  # só há 3 opções
        ("sábado", Pick.UNCLEAR),  # nenhum horário no sábado
        ("às 11h", Pick.UNCLEAR),
        ("nenhum desses serve", Pick.MORE),
        ("tem outro horário?", Pick.MORE),
        ("qual o valor do condomínio?", Pick.NONE),  # não é sobre os horários: segue normal
        ("", Pick.NONE),
    ],
)
def test_unclear_more_and_unrelated(text: str, pick: Pick) -> None:
    assert read_choice(text, OFFERED, TODAY).pick is pick


@pytest.mark.parametrize(
    ("text", "cancel"),
    [
        ("preciso desmarcar", True), ("quero cancelar a visita", True),
        ("não vou poder ir", True), ("não posso mais ir amanhã", True),
        ("quero cancelar minha reserva", False), ("vou poder ir sim", False),
    ],
)  # fmt: skip
def test_cancel_cue(text: str, cancel: bool) -> None:
    assert wants_to_cancel(text) is cancel


def test_labels_are_local_and_short() -> None:
    assert slot_label(THU_10) == "qui 10/12 às 10h"
    assert slot_label(FRI_15.replace(minute=30)) == "sex 11/12 às 15h30"
    assert long_label(THU_10) == "quinta-feira, 10/12, às 10h"
    assert long_label(datetime(2026, 12, 12, 9, 0, tzinfo=TIMEZONE)) == "sábado, 12/12, às 9h"


# --- Motor com a agenda em memória ----------------------------------------------------------


async def _say(chat: Chat, agenda: MemoryAgenda, text: str, **extra: object) -> TurnResult:
    ctx = TurnContext(
        today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=chat.state, history=[],
        new_text=text, catalog=chat.catalog, data_fresh=True, modalities=BOTH, agenda=agenda,
        **extra,  # type: ignore[arg-type]
    )  # fmt: skip
    result = await chat.engine.run(ctx)
    chat.state = result.state
    return result


async def test_visit_request_offers_slots_instead_of_handoff_then_holds_the_choice() -> None:
    agenda = MemoryAgenda(now=NOW)
    chat = Chat([extraction("visit", refers_to="LT02")])
    offered = await _say(chat, agenda, "Quero visitar o LT02")
    assert offered.handoff is None and "1) qua 09/12 às 10h30" in offered.text
    assert "A visita só vale depois da confirmação do corretor." in offered.text
    assert len(chat.state.offered_slots) == 3 and chat.state.offered_property == "LT02"
    held = await _say(chat, agenda, "2")
    assert held.llm_calls == []  # escolha lida sem IA
    start = chat.state.booking_start
    assert start is not None and held.text == render.visit_held("LT02", start)
    assert held.handoff is not None and held.handoff.reason == "visit"
    assert held.handoff.summary["visita_pre_agendada"] == long_label(start)
    assert held.handoff.summary["pre_agendamento_id"] == chat.state.booking_id
    assert chat.state.offered_slots == []
    assert "confirmado" not in held.text.lower()  # nunca confirma sozinho


async def test_first_offer_is_strictly_after_the_notice() -> None:
    agenda = MemoryAgenda(now=NOW)  # 8h + 2 h = 10h: 10h não se oferece, 10h30 sim
    slots = await agenda.offer("LT02")
    assert slots[0].start == NOW + timedelta(hours=2, minutes=30)


async def test_taken_slot_offers_again_and_more_shows_later_slots() -> None:
    agenda = MemoryAgenda(now=NOW)
    chat = Chat([extraction("visit", refers_to="LT02")])
    await _say(chat, agenda, "Quero visitar o LT02")
    first = chat.state.offered_slots[0]
    await agenda.hold(first, "LT02")  # outra conversa pegou o horário no meio
    again = await _say(chat, agenda, "1")
    assert again.text.startswith(render.VISIT_TAKEN) and first not in chat.state.offered_slots
    latest = max(chat.state.offered_slots)
    more = await _say(chat, agenda, "nenhum desses serve, tem outro?")
    assert all(s > latest for s in chat.state.offered_slots) and more.handoff is None


async def test_unclear_choice_asks_again_and_unrelated_message_drops_the_offer() -> None:
    agenda = MemoryAgenda(now=NOW)
    chat = Chat([extraction("visit", refers_to="LT02"), extraction("smalltalk")])
    await _say(chat, agenda, "Quero visitar o LT02")
    unclear = await _say(chat, agenda, "sábado")
    assert unclear.text == render.visit_choice_unclear(3) and chat.state.offered_slots
    await _say(chat, agenda, "obrigado, vou pensar")
    assert chat.state.offered_slots == []  # "a segunda" volta a ser a 2ª casa


async def test_cancel_after_hold_and_nothing_to_cancel() -> None:
    agenda = MemoryAgenda(now=NOW)
    chat = Chat([extraction("visit", refers_to="LT02")])
    await _say(chat, agenda, "Quero visitar o LT02")
    await _say(chat, agenda, "1")
    start = chat.state.booking_start
    assert start is not None and agenda.taken
    cancelled = await _say(chat, agenda, "não vou poder ir, pode desmarcar")
    assert cancelled.text == render.visit_cancelled(start) and not agenda.taken
    assert chat.state.booking_id is None and cancelled.llm_calls == []


async def test_without_agenda_or_slots_the_visit_is_a_plain_handoff() -> None:
    chat = Chat([extraction("visit", refers_to="LT02")])
    plain = await chat.say("Quero visitar o LT02")  # Chat.say: sem agenda
    assert plain.handoff is not None and plain.handoff.reason == "visit"
    full = MemoryAgenda(now=NOW)
    full.settings = full.settings.__class__(horizon_days=1)
    for slot in await full.offer("LT02"):
        await full.hold(slot.start, "LT02")
    while slots := await full.offer("LT02"):
        for slot in slots:
            await full.hold(slot.start, "LT02")
    busy = Chat([extraction("visit", refers_to="LT02")])
    result = await _say(busy, full, "Quero visitar o LT02")
    assert result.handoff is not None and result.handoff.reason == "visit"


async def test_site_visit_hold_asks_for_the_callback_contact() -> None:
    """D083 + D085: no chat do site o pré-agendamento pede o contato de retorno."""
    agenda = MemoryAgenda(now=NOW)
    chat = Chat([extraction("visit", refers_to="LT02")])
    await _say(chat, agenda, "Quero visitar o LT02", returns_here=False)
    held = await _say(chat, agenda, "1", returns_here=False)
    assert held.text.endswith(render.CALLBACK_REQUEST) and chat.state.callback_requested
    assert isinstance(ConversationState().offered_slots, list)
