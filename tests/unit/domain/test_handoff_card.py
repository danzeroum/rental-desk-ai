"""D071: regras do cartão de passagem (espera, canal, wa.me, estimativa e permissões)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.handoff_card import (
    can_contact,
    can_set_outcome,
    channel_label,
    option_estimate,
    wa_link,
    waiting_label,
    waiting_long,
)

NOW = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("minutes", "label", "long"),
    [(0, "Esperando há 0 min", False), (4, "Esperando há 4 min", False),
     (30, "Esperando há 30 min", False), (31, "Esperando há 31 min", True),
     (60, "Esperando há 1 h", True), (125, "Esperando há 2 h 5 min", True),
     (24 * 60, "Esperando há 1 dia", True), (3 * 24 * 60 + 7, "Esperando há 3 dias", True)],
)  # fmt: skip
def test_waiting(minutes: int, label: str, long: bool) -> None:
    created = NOW - timedelta(minutes=minutes)
    assert waiting_label(created, NOW) == label
    assert waiting_long(created, NOW) is long


def test_clock_skew_never_shows_negative_wait() -> None:
    assert waiting_label(NOW + timedelta(minutes=2), NOW) == "Esperando há 0 min"


def test_channel_and_whatsapp_link() -> None:
    assert channel_label("whatsapp", simulated=False) == "WhatsApp"
    assert channel_label("telegram", simulated=False) == "Telegram"
    assert channel_label("whatsapp", simulated=True) == "Simulador"
    assert wa_link("+5513998124321") == "https://wa.me/5513998124321"
    assert wa_link(None) is None and wa_link("") is None


@pytest.mark.parametrize(
    ("status", "manager", "mine", "outcome", "contact"),
    [("open", True, False, False, True), ("open", False, False, False, False),
     ("assumed", False, True, True, True), ("assumed", False, False, False, False),
     ("assumed", True, False, True, True), ("closed", False, True, True, True),
     ("closed", False, False, False, False)],
)  # fmt: skip
def test_permissions(status: str, manager: bool, mine: bool, outcome: bool, contact: bool) -> None:
    assert can_set_outcome(status=status, is_manager=manager, assumed_by_me=mine) is outcome
    assert can_contact(is_manager=manager, assumed_by_me=mine) is contact


def test_estimate_comes_only_from_the_search_shown_to_the_client() -> None:
    season = {"modality": "temporada", "check_in": "2026-12-28", "check_out": "2027-01-02"}
    assert option_estimate(season, {"code": "C3", "total_cents": 640_000}) == (
        "R$ 6.400,00 por 5 noites"
    )
    assert option_estimate({}, {"code": "C3", "total_cents": 100}) == "R$ 1,00 pela estadia"
    bad_dates = {"check_in": "2026-12-28", "check_out": "2026-12-28"}
    assert option_estimate(bad_dates, {"total_cents": 100}) == "R$ 1,00 pela estadia"
    sale = {"modality": "venda"}
    assert option_estimate(sale, {"price_cents": 125_000_000}) == "Valor de venda: R$ 1.250.000,00"
    rent = {"modality": "locacao_anual"}
    assert option_estimate(rent, {"price_cents": 300_000}) == "Aluguel: R$ 3.000,00 por mês"
    assert option_estimate(sale, None) is None and option_estimate(sale, {"code": "X"}) is None
