"""Consumo do Cockpit (D124): taxas, limiares de fallback com amostra mínima e somas."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.domain import metering as m
from app.domain import operator_health as oh

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def usage(turns: int, fallback: int = 0, **kwargs: object) -> m.Usage:
    return m.Usage(turns=turns, fallback_or_rejected=fallback, **kwargs)  # type: ignore[arg-type]


def facts(real: m.Usage, drive: m.Usage | None = None) -> oh.TenantFacts:
    return oh.TenantFacts(
        tenant_id="t1", name="Alfa", status="active", paused_at=None, catalog_version=1,
        catalog_hash="a" * 64, catalog_approved_at=NOW, oldest_draft_at=None,
        last_activity_at=NOW, demos_active=0, demos_total=0, last_critical_error_at=None,
        usage=m.TenantUsage(real=real, test_drive=drive or m.Usage()),
    )  # fmt: skip


def test_zero_turns_has_no_rates_and_low_sample() -> None:
    block = m.usage_block(m.Usage())
    assert block["turnos"] == 0
    assert block["taxa_fallback_recusa_pct"] is None
    assert block["taxa_passagem_corretor_pct"] is None
    assert block["p95_latencia_ms"] is None
    assert block["tokens_por_modelo"] == []
    assert m.fallback_level(m.Usage()) is m.FallbackLevel.LOW_SAMPLE


@pytest.mark.parametrize(("part", "whole", "expected"), [(0, 0, None), (1, 0, None),
                         (0, 5, 0.0), (1, 3, 33.3), (2, 3, 66.7), (5, 5, 100.0)])  # fmt: skip
def test_pct_never_divides_by_zero(part: int, whole: int, expected: float | None) -> None:
    assert m.pct(part, whole) == expected


@pytest.mark.parametrize(
    ("turns", "fallback", "level"),
    [
        (19, 19, m.FallbackLevel.LOW_SAMPLE),  # um turno a menos que o mínimo: não alerta
        (20, 0, m.FallbackLevel.OK),
        (20, 1, m.FallbackLevel.WARN),  # 5,0 % exatos: atenção
        (20, 2, m.FallbackLevel.CRIT),  # 10,0 % exatos: crítico
        (100, 4, m.FallbackLevel.OK),
        (100, 5, m.FallbackLevel.WARN),
        (100, 9, m.FallbackLevel.WARN),
        (100, 10, m.FallbackLevel.CRIT),
        (1000, 49, m.FallbackLevel.OK),  # 4,9 %
        (1000, 99, m.FallbackLevel.WARN),  # 9,9 %
    ],
)
def test_fallback_edges(turns: int, fallback: int, level: m.FallbackLevel) -> None:
    assert m.fallback_level(usage(turns, fallback)) is level


def test_thresholds_are_the_published_constants() -> None:
    assert (m.METERING_WINDOW_DAYS, m.FALLBACK_WARN_PCT, m.FALLBACK_CRIT_PCT) == (30, 5.0, 10.0)
    assert m.MIN_REAL_TURNS == 20
    assert m.windows() == {
        "janela_dias": 30, "fallback_atencao_pct": 5.0, "fallback_critico_pct": 10.0,
        "minimo_turnos_reais": 20,
    }  # fmt: skip


def test_tenant_block_separates_real_from_test_drive() -> None:
    real = m.Usage(turns=40, elevated=3, fallback_or_rejected=1, handoffs=4, p95_latency_ms=900,
                   models=(m.ModelTokens("modelo-a", 40, 4000, 800),))  # fmt: skip
    drive = m.Usage(
        turns=10, fallback_or_rejected=10, models=(m.ModelTokens("modelo-a", 10, 9, 1),)
    )
    block = m.tenant_block(m.TenantUsage(real=real, test_drive=drive))
    assert block["real"] == {
        "turnos": 40, "turnos_elevados": 3, "taxa_fallback_recusa_pct": 2.5,
        "taxa_passagem_corretor_pct": 10.0, "p95_latencia_ms": 900,
        "tokens_por_modelo": [
            {"modelo": "modelo-a", "turnos": 40, "tokens_entrada": 4000, "tokens_saida": 800}
        ],
    }  # fmt: skip
    assert block["test_drive"]["taxa_fallback_recusa_pct"] == 100.0
    assert block["alerta_fallback"] == "ok"  # test-drive não entra no alerta


def test_merge_sums_tokens_by_model_and_keeps_worst_p95() -> None:
    a = m.Usage(turns=10, handoffs=1, p95_latency_ms=300,
                models=(m.ModelTokens("x", 10, 100, 10), m.ModelTokens("y", 1, 5, 5)))  # fmt: skip
    b = m.Usage(turns=5, handoffs=1, p95_latency_ms=700, models=(m.ModelTokens("y", 5, 500, 50),))
    merged = m.merge([a, b, m.Usage()])
    assert (merged.turns, merged.handoffs, merged.p95_latency_ms) == (15, 2, 700)
    assert merged.models == (m.ModelTokens("y", 6, 505, 55), m.ModelTokens("x", 10, 100, 10))
    assert m.merge([]) == m.Usage()


def test_global_block_counts_alerts_per_level() -> None:
    usages = [
        m.TenantUsage(real=usage(20, 2)), m.TenantUsage(real=usage(20, 1)),
        m.TenantUsage(real=usage(20)), m.TenantUsage(),
    ]  # fmt: skip
    block = m.global_block(usages)
    assert block["alertas_fallback"] == {
        "ok": 1, "atencao": 1, "critico": 1, "amostra_insuficiente": 1
    }  # fmt: skip
    assert block["real"]["turnos"] == 60
    assert block["real"]["taxa_fallback_recusa_pct"] == 5.0
    assert m.global_block([])["real"]["taxa_fallback_recusa_pct"] is None


def test_cockpit_light_uses_fallback_only_with_enough_real_turns() -> None:
    assert oh.light(facts(usage(20, 2)), NOW) == (oh.Light.RED, [oh.REASON_FALLBACK_CRIT])
    assert oh.light(facts(usage(20, 1)), NOW) == (oh.Light.YELLOW, [oh.REASON_FALLBACK_WARN])
    assert oh.light(facts(usage(19, 19)), NOW) == (oh.Light.GREEN, [])
    assert oh.light(facts(usage(0), drive=usage(50, 50)), NOW) == (oh.Light.GREEN, [])


def test_cockpit_carries_the_metering_block() -> None:
    probe = oh.Probe(ok=True, latency_ms=1)
    data = oh.build_cockpit(oh.GlobalFacts(probe, probe, None, 0), [facts(usage(20, 2))], NOW)
    assert data["janelas"]["consumo"] == m.windows()
    assert data["consumo"]["alertas_fallback"]["critico"] == 1
    assert data["tenants"][0]["consumo"]["alerta_fallback"] == "critico"
