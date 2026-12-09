"""Regras puras da gestão de imobiliárias pelo operador (D084)."""

from __future__ import annotations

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
