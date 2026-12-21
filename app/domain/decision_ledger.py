"""Livro de decisões (D123): uma linha por turno respondido, só com categorias e números.

Puro, sem I/O. Recebe o que o motor já decidiu (sem mudar nada no atendimento) e devolve um
`DecisionRecord` saneado para o writer (`app/workers/decision_ledger.py`) gravar **depois**
do commit do turno. É a fonte única de consumo do Cockpit (D124).

Nunca entra: telefone, nome, e-mail, CPF, Pix, IP, texto livre (do cliente ou do LLM),
endereço ou CEP do imóvel (D101), URL, segredo. Entram códigos de imóvel do catálogo (não
são dado pessoal), categorias fechadas e contagens. `elevated_details` só existe em turno
elevado (validador recusou ou caiu na frase fixa, ou houve passagem ao corretor) e só com as
chaves de `ELEVATED_KEYS`.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Final

from app.core.masking import mask_pii
from app.domain.decision import Action, HandoffReason
from app.domain.validator import Rejection


class ValidatorOutcome(StrEnum):
    APPROVED = "approved"
    """O LLM escreveu as frases e o validador aprovou de primeira."""
    REJECTED = "rejected"
    """O validador recusou ao menos uma tentativa; outra foi aprovada."""
    FALLBACK = "fallback"
    """Nenhuma tentativa passou (ou a IA caiu): saíram as frases fixas."""
    SKIPPED = "skipped"
    """Resposta sem frase do LLM (pergunta, regra, passagem, comando)."""


ELEVATED_OUTCOMES: Final = frozenset({ValidatorOutcome.REJECTED, ValidatorOutcome.FALLBACK})
ELEVATED_KEYS: Final = frozenset(
    {
        "validator_attempts",
        "validator_rejections",
        "rejection_codes",
        "fallback",
        "handoff_reason",
        "llm_unavailable",
        "llm_cost_cap",
        "refusal_fallback",
        "business_event",
        "business_hours",
    }
)
BUSINESS_EVENTS: Final = frozenset({"proposta_recebida"})
"""D129: evento de negócio anônimo do turno (só o nome; o resto fica na fila sob RLS)."""
REJECTION_CODES: Final = frozenset(
    {str(r) for r in Rejection} | {"llm_unavailable", "llm_cost_cap", "tipo_de_imovel_errado"}
)
HANDOFF_REASONS: Final = frozenset(str(r) for r in HandoffReason)
RULES: Final = frozenset(str(a) for a in Action) | {"quote"}
"""Ação efetiva do turno (a cotação focada, D068, passa por cima da ação decidida)."""

MAX_CODES: Final = 20
MAX_CODE_LEN: Final = 32
OTHER: Final = "outro"
_CODE: Final = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
"""O mesmo formato que a planilha aceita para código de imóvel (`app/importer/cells.py`)."""
_LONG_DIGITS: Final = re.compile(r"\d{10,}")
_LABEL: Final = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_MODEL: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}$")
_VERSION: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")
_HASH: Final = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class DecisionRecord:
    correlation_id: str
    is_test_drive: bool
    catalog_hash: str | None
    intent: str | None
    rule_applied: str | None
    validator_outcome: ValidatorOutcome
    handoff_reason: str | None
    llm_model: str | None
    prompt_version: str | None
    tokens_in: int
    tokens_out: int
    property_codes: tuple[str, ...]
    elevated_event: bool
    elevated_details: dict[str, Any] | None
    latency_ms: int | None = None
    snapshot_id: uuid.UUID | None = None
    """Só para o writer achar a versão do catálogo; não é gravado."""

    def with_latency(self, latency_ms: float) -> DecisionRecord:
        """Latência do turno medida pelo processador (motor + envio), em ms inteiros."""
        return replace(self, latency_ms=max(round(latency_ms), 0))


def _safe(text: str) -> bool:
    """Segunda trava: nada que pareça telefone, CPF, CNPJ, cartão, e-mail ou chave Pix."""
    return mask_pii(text) == text and not _LONG_DIGITS.search(text)


def clean_label(value: object) -> str | None:
    """Categoria em minúsculas, sem espaço: qualquer outra coisa (texto livre) vira `outro`."""
    if value is None or value == "":
        return None
    text = str(value)
    return text if _LABEL.match(text) and _safe(text) else OTHER


def clean_codes(codes: Iterable[object]) -> tuple[str, ...]:
    """Códigos curtos do catálogo, sem repetir, na ordem; o que não parece código fica fora."""
    seen: dict[str, None] = {}
    for code in codes:
        text = str(code or "").strip()
        if _CODE.match(text) and _safe(text) and len(seen) < MAX_CODES:
            seen.setdefault(text, None)
    return tuple(seen)


def clean_model(value: object) -> str | None:
    text = str(value or "").strip()
    return text if _MODEL.match(text) and _safe(text) else None


def _version(value: object) -> str | None:
    text = str(value or "").strip()
    return text if _VERSION.match(text) and _safe(text) else None


def outcome(validator: Mapping[str, Any] | None) -> ValidatorOutcome:
    if not validator:
        return ValidatorOutcome.SKIPPED
    if validator.get("fallback"):
        return ValidatorOutcome.FALLBACK
    if validator.get("rejections"):
        return ValidatorOutcome.REJECTED
    return ValidatorOutcome.APPROVED


def _rejection_codes(validator: Mapping[str, Any]) -> list[str]:
    raw = validator.get("rejections") or []
    flat = {str(code) for attempt in raw if isinstance(attempt, list) for code in attempt}
    return sorted(flat & REJECTION_CODES)


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def elevated_details(
    validator: Mapping[str, Any] | None,
    result: ValidatorOutcome,
    handoff_reason: str | None,
    *,
    llm_unavailable: bool,
    refusal_fallback: bool,
    business_event: str | None = None,
    business_hours: bool | None = None,
    llm_cost_cap: bool = False,
) -> dict[str, Any] | None:
    """Só em turno elevado; só chaves da lista fechada, valores numéricos ou de enumeração."""
    if result not in ELEVATED_OUTCOMES and handoff_reason is None:
        return None
    validator = validator or {}
    details: dict[str, Any] = {
        "validator_attempts": _int(validator.get("attempts")),
        "validator_rejections": len(validator.get("rejections") or []),
        "rejection_codes": _rejection_codes(validator),
        "fallback": result is ValidatorOutcome.FALLBACK,
        "handoff_reason": handoff_reason,
        "llm_unavailable": bool(llm_unavailable),
        "refusal_fallback": bool(refusal_fallback),
        # D135: pausa por teto de custo, nunca confundida com provedor fora do ar.
        "llm_cost_cap": bool(llm_cost_cap),
    }
    if business_event in BUSINESS_EVENTS:
        details["business_event"] = business_event
        details["business_hours"] = bool(business_hours)
    return details


def _tokens(calls: Sequence[Mapping[str, Any]], key: str) -> int:
    return sum(_int(c.get(key)) for c in calls)


def build_record(
    *,
    correlation_id: str,
    is_test_drive: bool,
    catalog_hash: str | None,
    intent: object,
    rule_applied: object,
    validator: Mapping[str, Any] | None,
    handoff_reason: object,
    llm_calls: Sequence[Mapping[str, Any]],
    prompt_version: object,
    property_codes: Iterable[object],
    llm_unavailable: bool = False,
    llm_cost_cap: bool = False,
    snapshot_id: uuid.UUID | None = None,
    business_event: str | None = None,
    business_hours: bool | None = None,
) -> DecisionRecord:
    result = outcome(validator)
    reason = str(handoff_reason) if handoff_reason is not None else None
    reason = reason if reason in HANDOFF_REASONS else (OTHER if reason else None)
    rule = str(rule_applied) if rule_applied is not None else None
    details = elevated_details(
        validator, result, reason, llm_unavailable=llm_unavailable,
        refusal_fallback=any(c.get("fallback_from") for c in llm_calls),
        business_event=business_event, business_hours=business_hours, llm_cost_cap=llm_cost_cap,
    )  # fmt: skip
    return DecisionRecord(
        correlation_id=correlation_id,
        is_test_drive=is_test_drive,
        catalog_hash=catalog_hash if catalog_hash and _HASH.match(catalog_hash) else None,
        intent=clean_label(intent),
        rule_applied=rule if rule in RULES else clean_label(rule),
        validator_outcome=result,
        handoff_reason=reason,
        llm_model=clean_model(llm_calls[-1].get("model")) if llm_calls else None,
        prompt_version=_version(prompt_version),
        tokens_in=_tokens(llm_calls, "input_tokens"),
        tokens_out=_tokens(llm_calls, "output_tokens"),
        property_codes=clean_codes(property_codes),
        elevated_event=details is not None,
        elevated_details=details,
        snapshot_id=snapshot_id,
    )
