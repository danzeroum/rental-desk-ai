"""Regras do app móvel (D098): janela de 24 h, quem responde, quem vê."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.app_rules import (
    MAX_TEXT,
    can_see_conversation,
    can_see_handoff,
    freeform_denied,
    reply_denied,
    text_problem,
    whatsapp_window,
)

NOW = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)


def _reply(**overrides: object) -> str | None:
    values: dict[str, object] = {
        "tenant_status": "active", "handoff_status": "assumed", "is_manager": False,
        "assumed_by_me": True, "opted_out": False,
    }  # fmt: skip
    values.update(overrides)
    denied = reply_denied(**values)  # type: ignore[arg-type]
    return denied.code if denied else None


def test_window_is_open_until_24h_after_the_last_client_message() -> None:
    last = NOW - timedelta(hours=23, minutes=59)
    window = whatsapp_window("whatsapp", last, NOW)
    assert window.applies
    assert window.can_send_freeform
    assert window.expires_at == last + timedelta(hours=24)
    assert freeform_denied(window) is None


def test_window_closes_at_exactly_24h_and_after() -> None:
    for elapsed in (timedelta(hours=24), timedelta(hours=24, minutes=1)):
        window = whatsapp_window("whatsapp", NOW - elapsed, NOW)
        assert not window.can_send_freeform
        denied = freeform_denied(window)
        assert denied is not None
        assert (denied.code, denied.status) == ("WHATSAPP_WINDOW_EXPIRED", 422)


def test_whatsapp_without_any_client_message_needs_a_template() -> None:
    window = whatsapp_window("whatsapp", None, NOW)
    assert window.applies
    assert not window.can_send_freeform


@pytest.mark.parametrize("channel", ["telegram", "web"])
def test_other_channels_have_no_window(channel: str) -> None:
    window = whatsapp_window(channel, NOW - timedelta(days=10), NOW)
    assert not window.applies
    assert window.can_send_freeform
    assert freeform_denied(window) is None


def test_whoever_assumed_and_the_manager_can_reply() -> None:
    assert _reply() is None
    assert _reply(is_manager=True, assumed_by_me=False) is None


def test_other_broker_cannot_reply() -> None:
    assert _reply(assumed_by_me=False) == "FORBIDDEN"


@pytest.mark.parametrize(
    ("status", "code"),
    [("onboarding", "TENANT_NOT_ACTIVE"), ("shadow", "TENANT_NOT_ACTIVE"),
     ("suspended", "TENANT_OUT_OF_SERVICE"), ("archived", "TENANT_OUT_OF_SERVICE")],
)  # fmt: skip
def test_tenant_status_blocks_sending_even_for_the_manager(status: str, code: str) -> None:
    assert _reply(tenant_status=status, is_manager=True) == code


def test_open_or_closed_handoff_cannot_be_answered() -> None:
    assert _reply(handoff_status="open") == "HANDOFF_NOT_ASSUMED"
    assert _reply(handoff_status=None) == "HANDOFF_NOT_ASSUMED"
    assert _reply(handoff_status="closed") == "CONFLICT"


def test_opted_out_client_receives_nothing_not_even_from_the_manager() -> None:
    """Decisão 2 (D098): a regra do painel é a mais restritiva e prevalece."""
    assert _reply(opted_out=True) == "CONFLICT"
    assert _reply(opted_out=True, is_manager=True) == "CONFLICT"


def test_broker_sees_open_handoffs_and_his_own_only() -> None:
    assert can_see_handoff(is_manager=False, status="open", assumed_by_me=False)
    assert can_see_handoff(is_manager=False, status="assumed", assumed_by_me=True)
    assert not can_see_handoff(is_manager=False, status="assumed", assumed_by_me=False)
    assert not can_see_handoff(is_manager=False, status="closed", assumed_by_me=False)
    assert can_see_handoff(is_manager=True, status="closed", assumed_by_me=False)


def test_conversation_is_visible_to_manager_or_who_assumed() -> None:
    assert can_see_conversation(is_manager=True, assumed_by_me=False)
    assert can_see_conversation(is_manager=False, assumed_by_me=True)
    assert not can_see_conversation(is_manager=False, assumed_by_me=False)


def test_text_limits() -> None:
    assert text_problem("Olá!") is None
    assert text_problem("x" * MAX_TEXT) is None
    assert text_problem("x" * (MAX_TEXT + 1)) is not None
    assert text_problem("   ") is not None
