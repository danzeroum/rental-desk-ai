"""Semáforo e montagem do Cockpit do operador (D122): limites das três janelas."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.domain import operator_health as oh

NOW = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)
JUST = timedelta(minutes=1)


def _facts(**overrides: object) -> oh.TenantFacts:
    base = oh.TenantFacts(
        tenant_id="t-1", name="Imobiliária Sol", status="active", paused_at=None,
        catalog_version=3, catalog_hash="a" * 64, catalog_approved_at=NOW - timedelta(days=10),
        oldest_draft_at=None, last_activity_at=NOW - timedelta(hours=2),
        demos_active=1, demos_total=4, last_critical_error_at=None,
    )  # fmt: skip
    return replace(base, **overrides)  # type: ignore[arg-type]


def _global(**overrides: object) -> oh.GlobalFacts:
    base = oh.GlobalFacts(oh.Probe(True, 3), oh.Probe(True, 1), "abc1234", 0)
    return replace(base, **overrides)  # type: ignore[arg-type]


def test_constants_are_the_agreed_windows() -> None:
    assert (oh.RECENT_ERROR_WINDOW_HOURS, oh.PENDING_DRAFT_WARN_DAYS) == (24, 7)
    assert oh.STALE_CATALOG_WARN_DAYS == 90


def test_healthy_tenant_is_green() -> None:
    assert oh.light(_facts(), NOW) == (oh.Light.GREEN, [])


@pytest.mark.parametrize(
    ("ago", "expected"),
    [
        (timedelta(hours=23, minutes=59), oh.Light.RED),
        (timedelta(hours=24) - JUST, oh.Light.RED),
        (timedelta(hours=24, minutes=1), oh.Light.GREEN),
    ],
)
def test_critical_error_window_edges(ago: timedelta, expected: oh.Light) -> None:
    level, reasons = oh.light(_facts(last_critical_error_at=NOW - ago), NOW)
    assert level is expected
    assert (oh.REASON_RECENT_ERROR in reasons) is (expected is oh.Light.RED)


@pytest.mark.parametrize(
    ("ago", "expected"),
    [
        (timedelta(days=6, hours=23, minutes=59), oh.Light.GREEN),
        (timedelta(days=7, minutes=1), oh.Light.YELLOW),
    ],
)
def test_pending_draft_edges(ago: timedelta, expected: oh.Light) -> None:
    assert oh.light(_facts(oldest_draft_at=NOW - ago), NOW)[0] is expected


@pytest.mark.parametrize(
    ("ago", "expected"),
    [
        (timedelta(days=89, hours=23, minutes=59), oh.Light.GREEN),
        (timedelta(days=90, minutes=1), oh.Light.YELLOW),
    ],
)
def test_stale_catalog_edges(ago: timedelta, expected: oh.Light) -> None:
    assert oh.light(_facts(catalog_approved_at=NOW - ago), NOW)[0] is expected


def test_active_without_catalog_is_red_but_onboarding_is_not() -> None:
    no_catalog = {"catalog_version": None, "catalog_hash": None, "catalog_approved_at": None}
    assert oh.light(_facts(**no_catalog), NOW) == (oh.Light.RED, [oh.REASON_NO_CATALOG])
    assert oh.light(_facts(status="onboarding", **no_catalog), NOW)[0] is oh.Light.GREEN


def test_pause_and_open_errors() -> None:
    assert oh.light(_facts(paused_at=NOW), NOW) == (oh.Light.YELLOW, [oh.REASON_PAUSED])
    level, reasons = oh.light(_facts(open_critical=2, paused_at=NOW), NOW)
    assert level is oh.Light.RED and reasons == [oh.REASON_OPEN_ERRORS, oh.REASON_PAUSED]


def test_ages_do_not_round_up() -> None:
    assert oh.age_days(NOW - timedelta(days=6, hours=23, minutes=59), NOW) == 6.9
    assert oh.age_days(None, NOW) is None
    assert oh.age_label(NOW - timedelta(days=3, hours=4), NOW) == "3 d 4 h"
    assert oh.age_label(NOW - timedelta(hours=2, minutes=5), NOW) == "2 h 5 min"
    assert oh.age_label(NOW - timedelta(minutes=7), NOW) == "7 min"
    assert oh.age_label(NOW + timedelta(minutes=7), NOW) == "0 min"
    assert oh.age_label(None, NOW) == "—"


def test_build_cockpit_shape_order_and_global_counts() -> None:
    red = _facts(tenant_id="t-r", name="zeta", last_critical_error_at=NOW - JUST)
    yellow = _facts(tenant_id="t-y", name="Beta", paused_at=NOW, demos_active=2)
    green = _facts(tenant_id="t-g", name="alfa", status="onboarding", demos_active=0)
    data = oh.build_cockpit(_global(import_errors_24h=3), [green, yellow, red], NOW)
    assert data["formato"] == "operador-saude/1"
    assert data["gerado_em"] == "2026-12-18T15:00:00+00:00"
    assert data["janelas"] == {
        "erros_recentes_horas": 24, "rascunho_pendente_dias": 7, "catalogo_antigo_dias": 90,
        "consumo": {"janela_dias": 30, "fallback_atencao_pct": 5.0, "fallback_critico_pct": 10.0,
                    "minimo_turnos_reais": 20},
    }  # fmt: skip
    assert [t["id"] for t in data["tenants"]] == ["t-r", "t-y", "t-g"]
    g = data["global"]
    assert g["postgres"] == {"ok": True, "latencia_ms": 3}
    assert g["versao_git"] == "abc1234"
    assert g["imobiliarias_por_situacao"] == {
        "onboarding": 1, "shadow": 0, "active": 2, "suspended": 0, "archived": 0,
    }  # fmt: skip
    assert g["test_drive_links_ativos"] == 3 and g["erros_importacao_24h"] == 3
    assert g["semaforo"] == {"vermelho": 1, "amarelo": 1, "verde": 1}
    tenant = data["tenants"][1]
    assert tenant["catalogo"]["hash_curto"] == "a" * 12
    assert tenant["catalogo"]["idade_aprovacao_dias"] == 10.0
    assert tenant["links"] == {
        "detalhe": "/operador/imobiliarias/t-y", "demos": "/operador/demo",
        "dossie": "/operador/imobiliarias/t-y/dossie-lgpd",
    }  # fmt: skip
    assert tenant["rascunho_pendente"] == {"existe": False, "idade_dias": None}


def test_zero_tenants_and_missing_sha() -> None:
    down = _global(postgres=oh.Probe(False, None), git_sha="  ")
    data = oh.build_cockpit(down, [], NOW)
    assert data["tenants"] == []
    assert data["global"]["versao_git"] == oh.NOT_INFORMED == "não informado"
    assert data["global"]["postgres"] == {"ok": False, "latencia_ms": None}
    assert data["global"]["semaforo"] == {"vermelho": 0, "amarelo": 0, "verde": 0}
