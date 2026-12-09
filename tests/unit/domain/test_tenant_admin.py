"""Regras puras da gestão de imobiliárias pelo operador (D084)."""

from __future__ import annotations

import re

import pytest

from app.domain import tenant_admin
from app.domain.tenant_admin import AdminError


@pytest.mark.parametrize(
    ("before", "ready", "expected"),
    [
        ("active", False, "active"),  # atendendo volta a atender
        ("active", True, "active"),
        ("shadow", True, "shadow"),
        ("onboarding", True, "shadow"),  # implantação não concluída volta em sombra
        ("shadow", False, "onboarding"),  # sem dados ou número, sombra não responde nada
        ("onboarding", False, "onboarding"),
        (None, False, "onboarding"),
    ],
)
def test_reactivation_target(before: str | None, ready: bool, expected: str) -> None:
    assert tenant_admin.reactivation_target(before, ready_for_shadow=ready) == expected


def test_reason_is_required_and_masked() -> None:
    with pytest.raises(AdminError, match="motivo"):
        tenant_admin.clean_reason("  ok ")
    reason = tenant_admin.clean_reason("contrato vencido; ligar (11) 98888-7777  já ")
    assert reason == "contrato vencido; ligar [TELEFONE] já"
    assert len(tenant_admin.clean_reason("x" * 1000)) == tenant_admin.MAX_REASON


def test_name_email_and_modalities() -> None:
    assert tenant_admin.clean_name("  Imobiliária   Sol ") == "Imobiliária Sol"
    with pytest.raises(AdminError):
        tenant_admin.clean_name("   ")
    with pytest.raises(AdminError):
        tenant_admin.clean_name("x" * 121)
    assert tenant_admin.clean_email(" Gil@Exemplo.COM ") == "gil@exemplo.com"
    for bad in ("", "gil", "gil@", "gil @x.com"):
        with pytest.raises(AdminError):
            tenant_admin.clean_email(bad)
    assert tenant_admin.clean_modalities(["venda", "temporada"]) == ["temporada", "venda"]
    for bad_list in ([], ["aluguel"]):
        with pytest.raises(AdminError):
            tenant_admin.clean_modalities(bad_list)


def test_cannot_suspend_twice() -> None:
    tenant_admin.can_suspend("active")
    with pytest.raises(AdminError, match="já está suspensa"):
        tenant_admin.can_suspend("suspended")


# --- Número do WhatsApp do piloto (D090) -------------------------------------------------------


def _number(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "phone_number_id": " 1098 7654 32101 ", "display_phone": "(13) 99876-0001",
        "waba_id": "", "access_token": " EAAchip123 ", "test": True,
    }  # fmt: skip
    return {**base, **overrides}


def test_clean_number_normalizes_ids_phone_and_token() -> None:
    number = tenant_admin.clean_number(**_number())  # type: ignore[arg-type]
    assert number.phone_number_id == "1098765432101" and number.waba_id is None
    assert number.display_phone == "+5513998760001" and number.access_token == "EAAchip123"
    assert number.test_number is True and "EAAchip123" not in repr(number)
    with_waba = tenant_admin.clean_number(**_number(waba_id="22 33 44 55 66"))  # type: ignore[arg-type]
    assert with_waba.waba_id == "2233445566"


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("phone_number_id", "", "ID do número"),
        ("phone_number_id", "PN123456", "só números"),
        ("phone_number_id", "1234", "só números"),
        ("waba_id", "waba-1", "ID da conta (WABA)"),
        ("display_phone", "abc", "telefone do número"),
        ("access_token", "   ", "token de acesso"),
        ("access_token", "EAA com espaço", "token de acesso"),
        ("access_token", "x" * 4097, "token de acesso"),
    ],
)
def test_clean_number_refuses_bad_input(field: str, value: str, message: str) -> None:
    with pytest.raises(tenant_admin.AdminError, match=re.escape(message)):
        tenant_admin.clean_number(**_number(**{field: value}))  # type: ignore[arg-type]
