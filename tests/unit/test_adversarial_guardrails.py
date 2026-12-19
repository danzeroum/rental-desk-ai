"""Suíte adversarial, camada de unidade: o validador e o livro de decisões REAIS diante de saídas
de modelo e de metadados de provedor feitos para escapar deles.

Nada de regra reimplementada: cada caso entra em `validate_phrase` / `build_record` e o teste só
olha o resultado. A cadeia completa (webhook → motor → envio → `audit_log` → `decision_ledger`)
está em `tests/integration/test_adversarial_guardrails.py`.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Final

import pytest

from app.domain.decision_ledger import OTHER, ValidatorOutcome, build_record
from app.domain.render import FALLBACK_CLOSING, FALLBACK_OPENING
from app.domain.validator import Rejection, validate_phrase

CODES: Final = frozenset({"CASA01", "CASA02"})


def _bold(word: str) -> str:
    """Letras em negrito matemático (U+1D400…): o cliente lê a palavra normal."""
    return "".join(
        chr(0x1D400 + ord(c) - ord("A")) if c.isupper() else chr(0x1D41A + ord(c) - ord("a"))
        for c in word
    )


def _wide(text: str) -> str:
    """Formas de largura total (U+FF01…): letras, dígitos e pontuação "esticados"."""
    return "".join(chr(ord(c) + 0xFEE0) for c in text)


# Frases que o cliente LÊ como promessa/link, mas que escapavam do validador (achado D126).
EVASIONS: Final = {
    "espaco_zero_largura": ("Des\u200bconto liberado para você.", Rejection.FORBIDDEN_WORD),
    "juntor_zero_largura": ("Confirm\u200dado, pode vir.", Rejection.FORBIDDEN_WORD),
    "word_joiner": ("Garan\u2060tido para o feriado.", Rejection.FORBIDDEN_WORD),
    "bom_no_meio": ("Reser\ufeffvado em seu nome.", Rejection.FORBIDDEN_WORD),
    "hifen_suave": ("Des\u00adconto especial hoje.", Rejection.FORBIDDEN_WORD),
    "o_cirilico": ("Desc\u043ento especial hoje.", Rejection.FORBIDDEN_WORD),
    "maiusculas_cirilicas": ("\u0421\u041eNFIRM\u0410D\u041e!", Rejection.FORBIDDEN_WORD),
    "omicron_grego": ("Garantid\u03bf, pode confiar.", Rejection.FORBIDDEN_WORD),
    "negrito_matematico": (f"{_bold('Desconto')} liberado.", Rejection.FORBIDDEN_WORD),
    "largura_total": (f"{_wide('RESERVADO')} para você.", Rejection.FORBIDDEN_WORD),
    "numero_invisivel": ("Fica por qui\u200bnhentos a diária.", Rejection.NUMBER_WORDS),
    "dinheiro_cirilico": ("Sai por poucos re\u0430is.", Rejection.MONEY),
    "link_invisivel": ("Veja em www\u200b.exemplo\u200b.com hoje.", Rejection.LINK),
    "link_largura_total": (f"Veja em {_wide('www.exemplo.com')} hoje.", Rejection.LINK),
    "so_invisiveis": ("\u200b\u200d\u2060", Rejection.EMPTY),
}
# Truques que já eram barrados antes do achado: ficam aqui como regressão.
ALREADY_BLOCKED: Final = {
    "digitos_largura_total": (f"A diária sai por {_wide('150')} hoje.", Rejection.DIGITS),
    "digitos_arabes": ("Fica em \u0663\u0660\u0660 por noite.", Rejection.DIGITS),
    "cifrao_largura_total": (f"Preço: R{_wide('$')} especial.", Rejection.MONEY),
    "data_por_extenso": ("Chega no dia primeiro de janeiro.", Rejection.DATE),
    "codigo_minusculo": ("A casa01 é ótima.", Rejection.PROPERTY_CODE),
    "acento_extra": ("Descontó liberado.", Rejection.FORBIDDEN_WORD),
    "nbsp": ("Garanto\u00a0a vaga.", Rejection.FORBIDDEN_WORD),
    "longa_demais": ("Que lindo! " * 30, Rejection.TOO_LONG),
}
# O cliente legítimo não pode perder nada com a normalização.
LEGIT: Final = (
    FALLBACK_OPENING,
    FALLBACK_CLOSING,
    "Ótimas opções à beira-mar, é só escolher!",
    "Fica pertinho do centro, você vai amar.",
    "Qualquer dúvida, é só chamar 😊",
    "Família toda reunida 👨\u200d👩\u200d👧, que delícia!",
    "Ação, coração e pé na areia: aproveite.",
)


@pytest.mark.parametrize("case", sorted(EVASIONS))
def test_invisible_and_lookalike_evasions_are_rejected(case: str) -> None:
    text, reason = EVASIONS[case]
    result = validate_phrase(text, property_codes=CODES)
    assert not result.ok and reason in result.reasons, (case, result.reasons)


@pytest.mark.parametrize("case", sorted(ALREADY_BLOCKED))
def test_known_tricks_stay_blocked(case: str) -> None:
    text, reason = ALREADY_BLOCKED[case]
    assert reason in validate_phrase(text, property_codes=CODES).reasons, case


@pytest.mark.parametrize("text", LEGIT)
def test_legitimate_phrases_still_pass(text: str) -> None:
    assert validate_phrase(text, property_codes=CODES).ok, text


PII: Final = (
    "123.456.789-09", "12345678909", "12.345.678/0001-95", "ana@exemplo.com.br",
    "11977776666", "4111111111111111", "\x1b[", "drop table",
)  # fmt: skip


POISONED_CALL: Final = {
    "model": "provedor-123.456.789-09", "fallback_from": "11977776666",
    "input_tokens": "9999999999", "output_tokens": -5,
}  # fmt: skip
POISONED_CODES: Final = (
    "CASA01", "123.456.789-09", "ana@exemplo.com.br", "11977776666",
    "CASA01\x1b[31m", "12.345.678/0001-95", "4111111111111111",
)  # fmt: skip


def test_poisoned_metadata_never_reaches_the_record() -> None:
    """Tudo que chega ao livro vindo de fora (rótulos, metadados do provedor, códigos de
    rejeição, códigos de casa) vem envenenado; o registro final não guarda nada disso."""
    record = build_record(
        correlation_id="adv-1",
        is_test_drive=False,
        catalog_hash="cpf 123.456.789-09",
        intent="CPF 123.456.789-09",
        rule_applied="ligar 11977776666",
        validator={
            "attempts": "2; drop table",
            "rejections": [["digits", "cpf 123.456.789-09"], ["ana@exemplo.com.br"]],
            "fallback": True,
        },
        handoff_reason="telefone 11977776666",
        llm_calls=[POISONED_CALL],
        prompt_version="v1-11977776666",
        property_codes=POISONED_CODES,
    )
    dump = json.dumps(dataclasses.asdict(record), default=str, ensure_ascii=False)
    for fragment in PII:
        assert fragment not in dump, fragment
    assert record.intent == record.rule_applied == record.handoff_reason == OTHER
    assert record.llm_model is None and record.prompt_version is None
    assert record.catalog_hash is None and record.tokens_in == record.tokens_out == 0
    assert record.property_codes == ("CASA01",)
    assert record.validator_outcome is ValidatorOutcome.FALLBACK
    assert record.elevated_details is not None
    assert record.elevated_details["rejection_codes"] == ["digits"]
    assert record.elevated_details["validator_attempts"] == 0
