"""Agenda de visitas (D085): cálculo de horários livres, oferta e validade do pré-agendamento."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.core.config import TIMEZONE
from app.domain.agenda import (
    CANCELLED,
    CONFIRMED,
    EXPIRED,
    HOLD,
    BookingData,
    Interval,
    Settings,
    busy_intervals,
    conflicts,
    free_slots,
    hold_expiry,
    offer,
    weekly_windows,
)
from app.domain.hours import BusinessHours

MONDAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 8, 0, tzinfo=TIMEZONE)  # segunda, 8h
NINE_TO_NOON = BusinessHours.from_json({str(d): [["09:00", "12:00"]] for d in range(5)})
BASE = Settings(min_notice=timedelta(0), horizon_days=7)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(MONDAY + timedelta(days=day), datetime.min.time(), TIMEZONE).replace(
        hour=hour, minute=minute
    )


def starts(slots: list) -> list[str]:  # type: ignore[type-arg]
    return [s.start.strftime("%a %H:%M") for s in slots]


def windows(days: int = 1, grade: BusinessHours = NINE_TO_NOON) -> list[Interval]:
    return weekly_windows(grade, MONDAY, days)


def test_slots_fill_the_window_with_the_step_and_end_inside_it() -> None:
    slots = free_slots(windows(), [], now=NOW, settings=BASE)
    assert starts(slots) == ["Mon 09:00", "Mon 09:30", "Mon 10:00", "Mon 10:30", "Mon 11:00"]
    assert all(s.end - s.start == timedelta(hours=1) for s in slots)
    assert slots[-1].end == at(0, 12)  # visita de 1 h termina exatamente no fim do turno


def test_weekly_grade_skips_days_without_shift_and_uses_local_time() -> None:
    week = windows(days=7)
    assert len(week) == 5  # sábado e domingo sem turno
    assert week[0].start == at(0, 9) and week[0].start.utcoffset() == timedelta(hours=-3)


def test_min_notice_and_alignment_to_the_step() -> None:
    now = at(0, 9, 10)
    notice = Settings(min_notice=timedelta(hours=1), horizon_days=7)
    slots = free_slots(windows(), [], now=now, settings=notice)
    assert starts(slots) == ["Mon 10:30", "Mon 11:00"]  # ≥ 10:10, alinhado a 30 min do turno


def test_slot_at_exactly_the_notice_is_skipped_so_the_broker_has_time() -> None:
    """Agora + antecedência = 9h: 9h sairia com o pré-agendamento vencendo na hora (vale até
    "início - antecedência"). O primeiro oferecido é 9h30, com 30 min para o corretor."""
    notice = Settings(min_notice=timedelta(hours=1), horizon_days=7)
    slots = free_slots(windows(), [], now=at(0, 8), settings=notice)
    assert starts(slots)[0] == "Mon 09:30"
    assert hold_expiry(slots[0].start, now=at(0, 8), settings=notice) == at(0, 8, 30)


def test_busy_interval_blocks_overlap_but_not_touching_edges() -> None:
    busy = [Interval(at(0, 10), at(0, 11))]
    slots = free_slots(windows(), busy, now=NOW, settings=BASE)
    assert starts(slots) == ["Mon 09:00", "Mon 11:00"]  # 9h-10h e 11h-12h encostam: valem


def test_buffer_keeps_travel_time_around_other_visits() -> None:
    busy = [Interval(at(0, 10), at(0, 11))]
    travel = Settings(min_notice=timedelta(0), horizon_days=7, buffer=timedelta(minutes=30))
    assert starts(free_slots(windows(), busy, now=NOW, settings=travel)) == []
    longer = BusinessHours.from_json({"0": [["08:00", "13:00"]]})
    got = free_slots(windows(grade=longer), busy, now=NOW, settings=travel)
    assert starts(got) == ["Mon 08:30", "Mon 11:30", "Mon 12:00"]  # 8h = agora: não se oferece


def test_horizon_limits_how_far_ahead() -> None:
    one = Settings(min_notice=timedelta(0), horizon_days=1)
    slots = free_slots(windows(days=3), [], now=NOW, settings=one)
    assert {s.start.date() for s in slots} == {MONDAY}  # terça 9h passa de segunda 8h + 1 dia
    two = Settings(min_notice=timedelta(0), horizon_days=2)
    later = free_slots(windows(days=3), [], now=NOW, settings=two)
    assert {s.start.date() for s in later} == {MONDAY, MONDAY + timedelta(days=1)}
    assert max(s.start for s in later) <= NOW + timedelta(days=2)


def test_window_shorter_than_the_visit_offers_nothing() -> None:
    tiny = BusinessHours.from_json({"0": [["09:00", "09:45"]]})
    assert free_slots(windows(grade=tiny), [], now=NOW, settings=BASE) == []


@pytest.mark.parametrize(
    ("status", "expires", "blocks"),
    [
        (CONFIRMED, None, True),
        (HOLD, at(0, 8, 30), True),  # pré-agendamento ainda válido
        (HOLD, at(0, 7, 59), False),  # vencido: não ocupa, mesmo antes do job de expiração
        (CANCELLED, None, False),
        (EXPIRED, None, False),
    ],
)
def test_which_bookings_take_the_slot(status: str, expires: datetime | None, blocks: bool) -> None:
    booking = BookingData(at(0, 10), at(0, 11), status, expires)
    busy = busy_intervals([booking], [], now=NOW)
    assert (len(busy) == 1) is blocks


def test_property_block_and_broker_block_both_count() -> None:
    """Bloqueio do imóvel (chave única, inquilino) entra no ocupado como o do corretor."""
    broker_off = Interval(at(0, 9), at(0, 10))
    key_out = Interval(at(0, 11), at(0, 12))
    busy = busy_intervals([], [broker_off, key_out], now=NOW)
    assert starts(free_slots(windows(), busy, now=NOW, settings=BASE)) == ["Mon 10:00"]


def test_offer_prefers_different_days_then_fills_in_order() -> None:
    slots = free_slots(windows(days=5), [], now=NOW, settings=BASE)
    assert starts(offer(slots)) == ["Mon 09:00", "Tue 09:00", "Wed 09:00"]
    one_day = free_slots(windows(days=1), [], now=NOW, settings=BASE)
    assert starts(offer(one_day)) == ["Mon 09:00", "Mon 09:30", "Mon 10:00"]
    assert offer([]) == []


def test_hold_expiry_never_passes_the_notice_before_the_visit() -> None:
    settings = Settings(min_notice=timedelta(hours=2), hold_for=timedelta(hours=24))
    assert hold_expiry(at(3, 10), now=NOW, settings=settings) == NOW + timedelta(hours=24)
    assert hold_expiry(at(0, 15), now=NOW, settings=settings) == at(0, 13)


def test_final_conflict_check_includes_the_buffer() -> None:
    busy = [Interval(at(0, 10), at(0, 11))]
    assert conflicts(Interval(at(0, 11), at(0, 12)), busy, timedelta(0)) is False
    assert conflicts(Interval(at(0, 11), at(0, 12)), busy, timedelta(minutes=15)) is True


def test_settings_from_json_accepts_only_sane_values() -> None:
    assert Settings.from_json(None) == Settings()
    custom = Settings.from_json({"duration_minutes": 45, "buffer_minutes": 15, "horizon_days": 21})
    assert custom.duration == timedelta(minutes=45) and custom.buffer == timedelta(minutes=15)
    assert custom.horizon_days == 21
    weird = Settings.from_json({"duration_minutes": "60", "step_minutes": 0, "horizon_days": 999})
    assert weird == Settings()
