"""Livro de decisões (D123): saneamento puro, resultado do validador e detalhes elevados."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.domain import decision_ledger as dl

HASH = "ab" * 32
CALLS: list[dict[str, Any]] = [
    {"purpose": "extractor", "model": "S5-br-sp", "input_tokens": 900, "output_tokens": 120},
    {"purpose": "writer", "model": "claude-haiku-5-5", "fallback_from": None,
     "input_tokens": 300, "output_tokens": 40, "latency_ms": 800},
]  # fmt: skip


def _record(**overrides: Any) -> dl.DecisionRecord:
    values: dict[str, Any] = {
        "correlation_id": "c-1", "is_test_drive": False, "catalog_hash": HASH,
        "intent": "search", "rule_applied": "search",
        "validator": {"attempts": 1, "rejections": [], "fallback": False},
        "handoff_reason": None, "llm_calls": CALLS, "prompt_version": "extracao-v1",
        "property_codes": ["CASA06", "CASA01"],
    }  # fmt: skip
    values.update(overrides)
    return dl.build_record(**values)


@pytest.mark.parametrize(
    ("validator", "expected"),
    [
        ({}, dl.ValidatorOutcome.SKIPPED),
        (None, dl.ValidatorOutcome.SKIPPED),
        ({"attempts": 1, "rejections": [], "fallback": False}, dl.ValidatorOutcome.APPROVED),
        ({"attempts": 2, "rejections": [["digits"]], "fallback": False},
         dl.ValidatorOutcome.REJECTED),
        ({"attempts": 2, "rejections": [["digits"], ["money"]], "fallback": True},
         dl.ValidatorOutcome.FALLBACK),
    ],
)  # fmt: skip
def test_validator_outcome(validator: Any, expected: dl.ValidatorOutcome) -> None:
    assert dl.outcome(validator) is expected


def test_plain_turn_is_not_elevated_and_sums_tokens() -> None:
    record = _record()
    assert record.validator_outcome is dl.ValidatorOutcome.APPROVED
    assert (record.elevated_event, record.elevated_details) == (False, None)
    assert (record.tokens_in, record.tokens_out) == (1200, 160)
    assert record.llm_model == "claude-haiku-5-5"  # o que respondeu por último
    assert record.property_codes == ("CASA06", "CASA01")
    assert record.catalog_hash == HASH and record.prompt_version == "extracao-v1"


def test_rejected_turn_carries_only_whitelisted_details() -> None:
    free_text = "o texto livre que o LLM escreveu: R$ 500"
    validator = {"attempts": 2, "fallback": False, "rejections": [["digits", free_text]]}
    record = _record(validator=validator)
    assert record.elevated_event is True
    details = record.elevated_details
    assert details is not None
    assert set(details) == dl.ELEVATED_KEYS - {"business_event", "business_hours"}
    assert details["rejection_codes"] == ["digits"]  # o texto livre ficou fora
    assert details["validator_attempts"] == 2 and details["validator_rejections"] == 1
    assert "R$" not in str(details)


def test_proposal_event_is_anonymous_and_whitelisted() -> None:
    """D129: o livro guarda só `proposta_recebida` e a flag de horário; nada do lance."""
    record = _record(handoff_reason="proposal", business_event="proposta_recebida",
                     business_hours=False)  # fmt: skip
    details = record.elevated_details
    assert details is not None and set(details) == dl.ELEVATED_KEYS
    assert details["business_event"] == "proposta_recebida"
    assert details["business_hours"] is False


def test_unknown_business_event_is_dropped() -> None:
    record = _record(handoff_reason="proposal", business_event="tenho 400 mil à vista",
                     business_hours=True)  # fmt: skip
    details = record.elevated_details
    assert details is not None and "business_event" not in details
    assert "400" not in str(details)


def test_handoff_elevates_even_when_validator_was_skipped() -> None:
    record = _record(validator={}, handoff_reason="visit", llm_unavailable=True)
    assert record.validator_outcome is dl.ValidatorOutcome.SKIPPED
    assert record.elevated_details is not None
    assert record.elevated_details["handoff_reason"] == "visit"
    assert record.elevated_details["llm_unavailable"] is True
    assert _record(handoff_reason="motivo livre do cliente").handoff_reason == dl.OTHER


def test_refusal_fallback_flag() -> None:
    calls = [{**CALLS[1], "fallback_from": "claude-opus-5-5"}]
    record = _record(llm_calls=calls, validator={"attempts": 1, "rejections": [["x"]]})
    assert record.elevated_details is not None
    assert record.elevated_details["refusal_fallback"] is True
    assert record.elevated_details["rejection_codes"] == []  # "x" não é código conhecido


@pytest.mark.parametrize(
    "pii",
    ["+55 11 98888-7777", "ana@exemplo.com", "123.456.789-09", "12345678909", "5511988887777",
     "11988887777", "Rua Privada D101, 999", "https://crm.example.com/feed.xml?token=segredo",
     "quero a casa amanhã"],
)  # fmt: skip
def test_free_text_never_survives_any_field(pii: str) -> None:
    record = _record(
        intent=pii, rule_applied=pii, handoff_reason=pii, prompt_version=pii,
        property_codes=[pii, "CASA06"], catalog_hash=pii,
        llm_calls=[{"model": pii, "input_tokens": -5, "output_tokens": "9"}],
    )  # fmt: skip
    assert pii not in repr(record)
    assert record.intent == record.rule_applied == record.handoff_reason == dl.OTHER
    assert record.property_codes == ("CASA06",)
    assert (record.catalog_hash, record.llm_model, record.prompt_version) == (None, None, None)
    assert (record.tokens_in, record.tokens_out) == (0, 0)


def test_codes_are_deduplicated_and_capped() -> None:
    codes = [f"C{i:02d}" for i in range(30)] + ["C00", "", None, "X" * 40, "casa06"]
    cleaned = dl.clean_codes(codes)
    assert len(cleaned) == dl.MAX_CODES and cleaned[0] == "C00" and len(set(cleaned)) == 20


def test_empty_values_and_latency() -> None:
    record = _record(intent=None, rule_applied=None, llm_calls=[], property_codes=[])
    assert (record.intent, record.rule_applied, record.llm_model) == (None, None, None)
    snapshot = uuid.uuid4()
    timed = _record(snapshot_id=snapshot).with_latency(12.6)
    assert (timed.latency_ms, timed.snapshot_id) == (13, snapshot)
    assert _record().with_latency(-3).latency_ms == 0
    assert dl.clean_label("quote") == "quote" and dl.clean_label("Quote!") == dl.OTHER
