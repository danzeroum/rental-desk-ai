"""Test-drive por link (D106): validade, limite, modo, elegibilidade, cota e telefones."""

from __future__ import annotations

import itertools
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.domain import test_drive as td
from app.domain.simulation import PERSONAS, is_simulated_phone

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[3]


def test_settings_defaults_and_bounds() -> None:
    s = td.parse_settings("  visita   à Rita ", "4h", "", "cliente")
    assert (s.label, s.max_messages, s.mode) == ("visita à Rita", 200, td.Mode.CLIENTE)
    assert s.expires_at(NOW) == NOW + timedelta(hours=4)
    assert td.parse_settings("x", "3d", "10", "apresentacao").validity.duration == timedelta(days=3)
    assert td.parse_settings("x", "7d", "2000", "cliente").max_messages == 2000


@pytest.mark.parametrize(
    ("label", "validity", "limit", "mode", "fragment"),
    [
        ("   ", "4h", "200", "cliente", "rótulo"),
        ("x", "1d", "200", "cliente", "validade"),
        ("x", "4h", "9", "cliente", "de 10 a 2000"),
        ("x", "4h", "2001", "cliente", "de 10 a 2000"),
        ("x", "4h", "dez", "cliente", "número"),
        ("x", "4h", "200", "vendas", "modo"),
    ],
)
def test_settings_refused_with_clear_reason(
    label: str, validity: str, limit: str, mode: str, fragment: str
) -> None:
    with pytest.raises(td.LinkError, match=fragment):
        td.parse_settings(label, validity, limit, mode)


def test_label_is_trimmed_to_limit() -> None:
    assert len(td.clean_label("a" * 500)) == td.MAX_LABEL


@pytest.mark.parametrize(
    ("status", "catalog", "ok"),
    [
        ("active", True, True),
        ("active", False, False),
        ("onboarding", True, True),  # D117: sem número na Meta ainda, com planilha no ar
        ("onboarding", False, False),
        ("shadow", True, False),  # sombra não responde ao cliente: o visitante ficaria sem resposta
        ("suspended", True, False),
        ("archived", True, False),
    ],
)
def test_active_or_onboarding_with_approved_catalog_is_eligible(
    status: str, catalog: bool, ok: bool
) -> None:
    assert (td.eligibility_problem(status=status, has_catalog=catalog) is None) is ok


@pytest.mark.parametrize(
    ("status", "catalog", "reason"),
    [
        ("onboarding", False, "ainda não tem planilha aprovada"),
        ("shadow", True, "modo sombra"),
        ("suspended", True, "suspensa ou arquivada"),
        ("archived", False, "suspensa ou arquivada"),
    ],
)
def test_refusal_reason_names_the_cause(status: str, catalog: bool, reason: str) -> None:
    problem = td.eligibility_problem(status=status, has_catalog=catalog)
    assert problem is not None and reason in problem


@pytest.mark.parametrize(
    ("status", "phone", "answered"),
    [
        ("active", "real", True),
        ("shadow", "real", True),  # sombra processa (a resposta fica só no registro)
        ("active", "test_drive", True),
        ("onboarding", "test_drive", True),  # D117: só o visitante do test-drive
        ("onboarding", "real", False),  # cliente real de quem está em implantação: não atende
        ("onboarding", "persona", False),  # simulador do operador: fora da exceção
        ("onboarding", None, False),
        ("suspended", "test_drive", False),
        ("archived", "test_drive", False),
        ("suspended", "real", False),
    ],
)
def test_worker_answers_onboarding_only_for_test_drive_visitors(
    status: str, phone: str | None, answered: bool
) -> None:
    numbers = {
        "real": "+5513988887777",
        "test_drive": td.visitor_phone(set()),
        "persona": PERSONAS[0].phone,
        None: None,
    }
    assert td.worker_answers(status=status, phone=numbers[phone]) is answered


def test_link_status_precedence() -> None:
    later = NOW + timedelta(hours=1)

    def status(**kw: object) -> td.LinkStatus:
        base: dict[str, object] = {
            "now": NOW, "expires_at": later, "revoked_at": None, "purged_at": None,
            "used": 0, "limit": 10,
        }  # fmt: skip
        return td.link_status(**{**base, **kw})  # type: ignore[arg-type]

    assert status() is td.LinkStatus.ACTIVE
    assert status(used=10) is td.LinkStatus.EXHAUSTED
    assert status(expires_at=NOW) is td.LinkStatus.EXPIRED  # vence no instante exato
    assert status(revoked_at=NOW, expires_at=NOW) is td.LinkStatus.REVOKED
    assert status(purged_at=NOW, revoked_at=NOW) is td.LinkStatus.PURGED
    assert td.opens(td.LinkStatus.EXHAUSTED) and not td.opens(td.LinkStatus.EXPIRED)


def test_quota_warns_from_80_percent() -> None:
    assert td.Quota(159, 200).warning is None
    assert td.Quota(160, 200).warning == (
        "Restam 40 mensagens neste link (o limite vale para todos os visitantes)."
    )
    assert "Restam 1 mensagem " in (td.Quota(9, 10).warning or "")
    assert "chegou ao limite" in (td.Quota(10, 10).warning or "")
    assert td.Quota(12, 10).left == 0


def test_visitor_phone_is_simulated_and_outside_personas() -> None:
    phone = td.visitor_phone(set())
    assert phone is not None and len(phone) == 16  # "+" e 15 dígitos (máximo do E.164)
    assert is_simulated_phone(phone) and td.is_test_drive_phone(phone)
    assert not any(td.is_test_drive_phone(p.phone) for p in PERSONAS)


def test_visitor_phone_skips_taken_and_gives_up() -> None:
    digits = itertools.cycle("0001")
    first = td.visitor_phone(set(), choice=lambda _: next(digits))
    assert first == f"+{td.TEST_DRIVE_PREFIX}0001"
    again = itertools.cycle("00010002")
    assert td.visitor_phone({first}, choice=lambda _: next(again)).endswith("0002")  # type: ignore[union-attr]
    same = itertools.cycle("0001")
    assert td.visitor_phone({first}, choice=lambda _: next(same)) is None


def test_automated_tests_never_write_the_test_drive_range() -> None:
    """Testes automatizados não usam números fixos da sub-faixa do test-drive (D106): a
    sub-faixa é só dos visitantes reais, que o expurgo do link apaga."""
    prefix = td.TEST_DRIVE_PREFIX
    pattern = re.compile(rf"\+?{prefix}\d")
    offenders = [
        str(path.relative_to(ROOT))
        for path in (ROOT / "tests").rglob("*")
        if path.suffix in {".py", ".yaml", ".json"} and pattern.search(path.read_text("utf-8"))
    ]
    assert offenders == []
