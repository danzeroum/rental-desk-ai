"""Atividade do Atendimento (D127): régua de horário comercial e agregação, sem banco."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import TIMEZONE
from app.domain.activity import (
    HOLIDAYS,
    LedgerTurn,
    is_business_hours,
    percent,
    period_days,
    summarize,
)


def _brt(day: str, hhmm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=TIMEZONE)


@pytest.mark.parametrize(
    ("day", "hhmm", "inside"),
    [
        ("2026-12-18", "17:59", True),  # sexta
        ("2026-12-18", "18:00", False),
        ("2026-12-19", "12:59", True),  # sábado
        ("2026-12-19", "13:00", False),
        ("2026-12-19", "08:59", False),
        ("2026-12-20", "11:00", False),  # domingo
        ("2026-12-21", "08:59", False),  # segunda
        ("2026-12-21", "09:00", True),
        ("2026-12-25", "11:00", False),  # Natal numa sexta
        ("2026-11-20", "11:00", False),  # Consciência Negra numa sexta
        ("2026-12-24", "11:00", True),  # véspera não é feriado
    ],
)
def test_business_hours_edges(day: str, hhmm: str, inside: bool) -> None:
    assert is_business_hours(_brt(day, hhmm)) is inside


def test_utc_is_converted_to_sao_paulo() -> None:
    # 21:30 UTC de sexta = 18:30 BRT (fora); 20:59 UTC = 17:59 BRT (dentro).
    assert is_business_hours(datetime(2026, 12, 18, 20, 59, tzinfo=UTC)) is True
    assert is_business_hours(datetime(2026, 12, 18, 21, 30, tzinfo=UTC)) is False
    # 02:00 UTC de sábado ainda é sexta 23:00 em São Paulo.
    assert is_business_hours(datetime(2026, 12, 19, 2, 0, tzinfo=UTC)) is False
    # 12:00 UTC de segunda = 09:00 BRT: abre.
    assert is_business_hours(datetime(2026, 12, 21, 12, 0, tzinfo=UTC)) is True
    # Natal começa à meia-noite de Brasília (03:00 UTC), não à meia-noite UTC.
    assert is_business_hours(datetime(2026, 12, 25, 2, 59, tzinfo=UTC)) is False  # 23:59 de 24/12
    assert is_business_hours(datetime(2026, 12, 24, 14, 0, tzinfo=UTC)) is True


def test_naive_datetime_is_refused() -> None:
    with pytest.raises(ValueError, match="fuso"):
        is_business_hours(datetime(2026, 12, 18, 10, 0))  # noqa: DTZ001 - o caso testado


def test_holiday_list_is_the_fixed_national_dates() -> None:
    assert sorted(HOLIDAYS, key=lambda dm: (dm[1], dm[0])) == [
        (1, 1), (21, 4), (1, 5), (7, 9), (12, 10), (2, 11), (15, 11), (20, 11), (25, 12),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("value", "days"), [("7", 7), ("30", 30), (None, 30), ("15", 30), ("x", 30), ("-7", 30)]
)
def test_period_days_accepts_only_7_or_30(value: str | None, days: int) -> None:
    assert period_days(value) == days


@pytest.mark.parametrize(
    ("part", "total", "pct"), [(34, 120, 28), (1, 8, 13), (1, 3, 33), (2, 3, 67), (0, 0, 0),
                               (5, 5, 100), (1, 200, 1), (1, 201, 0)],
)  # fmt: skip
def test_percent_rounds_half_up(part: int, total: int, pct: int) -> None:
    assert percent(part, total) == pct


def _turn(
    at: datetime, outcome: str = "approved", handoff: str | None = None, codes: tuple[str, ...] = ()
) -> LedgerTurn:
    return LedgerTurn(at, outcome, handoff, codes)


def test_summarize_counts_every_indicator() -> None:
    inside, outside = _brt("2026-12-21", "10:00"), _brt("2026-12-20", "10:00")
    turns = [
        _turn(inside, codes=("MA-101", "MA-102")),
        _turn(inside, "rejected", codes=("MA-101", "MA-101")),  # repetido conta 1 vez
        _turn(outside, "fallback", handoff="pedido_humano"),
        _turn(outside, "skipped", handoff="sem_disponibilidade", codes=("MA-204",)),
        _turn(inside + timedelta(hours=9), codes=("MA-305", "MA-102", "MA-999", "MA-001")),
    ]
    s = summarize(turns)
    assert s.turns == 5 and not s.empty
    assert (s.out_of_hours.part, s.out_of_hours.total, s.out_of_hours.pct) == (3, 5, 60)
    assert (s.handoffs.part, s.handoffs.pct) == (2, 40)
    assert s.guards == 2
    assert s.top_codes == (("MA-101", 2), ("MA-102", 2), ("MA-001", 1), ("MA-204", 1),
                           ("MA-305", 1))  # fmt: skip


def test_summarize_empty() -> None:
    s = summarize([])
    assert s.empty and s.turns == 0 and s.out_of_hours.pct == 0 and s.top_codes == ()
