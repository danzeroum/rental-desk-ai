"""Motivo dado ao corretor quando a equipe combina a visita (D089, ajustado na D090)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.domain import notices
from app.workers.visits import LIMIT, NO_SLOT, UNREACHABLE, VisitOutcome, _escalation_reason


@pytest.mark.parametrize(
    ("within_limit", "reachable", "had_slots", "why", "line"),
    [
        (False, True, False, LIMIT, notices.CLIENT_TEAM_SCHEDULES),
        (False, False, False, LIMIT, notices.CLIENT_TEAM_SCHEDULES),
        (True, True, False, NO_SLOT, notices.CLIENT_NO_OTHER_SLOT),
        (True, False, False, UNREACHABLE, notices.CLIENT_UNREACHABLE_TEAM),
        (True, True, True, UNREACHABLE, notices.CLIENT_UNREACHABLE_TEAM),  # envio falhou
    ],
)
def test_escalation_reason_and_broker_line(
    within_limit: bool, reachable: bool, had_slots: bool, why: str, line: str
) -> None:
    found = _escalation_reason(within_limit=within_limit, reachable=reachable, had_slots=had_slots)
    assert found == why
    outcome = VisitOutcome(uuid.uuid4(), datetime(2026, 12, 15, tzinfo=UTC), escalated=True,
                           why=found)  # fmt: skip
    assert outcome.client_line() == line
