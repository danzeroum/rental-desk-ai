"""Agenda externa (D089), parte pura: evento sem dado pessoal, limite de novas ofertas e o
resumo da passagem com a visita pré-agendada."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.core.config import TIMEZONE
from app.domain.agenda import MAX_REOFFERS, Interval, Settings
from app.domain.calendar_sync import EVENT_TITLE_MAX, merge_busy, visit_event
from app.domain.notices import MEMBER_HELP, summary_text

START = datetime(2026, 12, 15, 10, 0, tzinfo=TIMEZONE)
END = START + timedelta(hours=1)
PANEL = "https://app.exemplo.com/painel/passagens#passagem-1"


def test_visit_event_has_property_time_and_panel_link_only() -> None:
    event = visit_event(property_code="CASA03", property_title="Casa com piscina",
                        neighborhood="Riviera", start=START, end=END, panel_url=PANEL)  # fmt: skip
    assert event.title == "Visita CASA03 · Casa com piscina"
    assert (event.start, event.end) == (START, END)
    assert event.description.splitlines() == [
        "Imóvel: CASA03",
        "Anúncio: Casa com piscina",
        "Bairro: Riviera",
        "Contato do cliente e conversa: na passagem do painel.",
        PANEL,
        "Agendada pelo Assistente Certo.",
    ]


def test_visit_event_without_property_and_with_long_title() -> None:
    bare = visit_event(property_code=None, property_title=None, neighborhood=None,
                       start=START, end=END, panel_url=PANEL)  # fmt: skip
    assert bare.title == "Visita imóvel a definir"
    assert "Bairro" not in bare.description and "Anúncio" not in bare.description
    long = visit_event(property_code="CASA03", property_title="x" * 300, neighborhood=None,
                       start=START, end=END, panel_url=PANEL)  # fmt: skip
    assert len(long.title) == EVENT_TITLE_MAX and long.title.startswith("Visita CASA03 · x")


def test_merge_busy_sorts_and_drops_repeats() -> None:
    a, b = Interval(START, END), Interval(START - timedelta(hours=2), START - timedelta(hours=1))
    assert merge_busy([a], [b, a], []) == [b, a]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 2),
        ({}, 2),
        ({"max_reoffers": 0}, 0),
        ({"max_reoffers": MAX_REOFFERS}, 5),
        ({"max_reoffers": 6}, 2),
        ({"max_reoffers": -1}, 2),
        ({"max_reoffers": True}, 2),
        ({"max_reoffers": "3"}, 2),
        ({"max_reoffers": 1.0}, 2),
    ],
)
def test_max_reoffers_defaults_to_two_and_accepts_zero_to_five(
    raw: dict[str, object] | None, expected: int
) -> None:
    assert Settings.from_json(raw).max_reoffers == expected


def test_booleans_never_count_as_numbers_in_agenda_settings() -> None:
    settings = Settings.from_json(
        {"buffer_minutes": True, "horizon_days": True, "min_notice_minutes": False}
    )
    assert settings == Settings()


def test_summary_shows_the_held_visit_and_how_to_decline() -> None:
    text = summary_text({"visita_pre_agendada": "terça-feira, 15/12, às 10h"})
    assert text == "visita pré-agendada terça-feira, 15/12, às 10h (2 recusa o horário)"
    assert "\n" not in text
    assert summary_text({}) == "sem detalhes ainda"
    assert "2 recusa o horário da visita" in MEMBER_HELP
