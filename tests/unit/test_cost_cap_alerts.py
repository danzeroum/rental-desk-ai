"""Testes do push de teto de custo (Alerta 2): funcoes puras."""

from __future__ import annotations

from decimal import Decimal

from app.scheduler.alerts import cost_cap_mensagem, cost_cap_nivel, cost_cap_redis_key


def test_abaixo_de_setenta_por_cento_nao_alerta() -> None:
    assert cost_cap_nivel(Decimal("6.99"), Decimal("10")) is None


def test_exatamente_setenta_por_cento_dispara_alerta_70() -> None:
    assert cost_cap_nivel(Decimal("7"), Decimal("10")) == "alerta_70"


def test_entre_setenta_e_cem_por_cento_continua_alerta_70() -> None:
    assert cost_cap_nivel(Decimal("9.5"), Decimal("10")) == "alerta_70"


def test_no_teto_e_acima_dispara_atingido() -> None:
    assert cost_cap_nivel(Decimal("10"), Decimal("10")) == "atingido"
    assert cost_cap_nivel(Decimal("12.34"), Decimal("10")) == "atingido"


def test_sem_teto_valido_nunca_alerta() -> None:
    assert cost_cap_nivel(Decimal("5"), Decimal("0")) is None
    assert cost_cap_nivel(Decimal("5"), Decimal("-1")) is None


def test_chave_segue_formato_fixado_do_contrato() -> None:
    base = cost_cap_redis_key("t-1", "alerta_70", "2026-12")
    assert base == "btv:alert:cost_cap:t-1:alerta_70:2026-12"
    assert cost_cap_redis_key("t-1", "atingido", "2026-12") != base
    assert cost_cap_redis_key("t-1", "alerta_70", "2027-01") != base
    assert cost_cap_redis_key("t-2", "alerta_70", "2026-12") != base


def test_mensagem_traz_nome_estado_e_valores() -> None:
    msg = cost_cap_mensagem("Imobiliaria X", "alerta_70", Decimal("7"), Decimal("10"))
    assert "Imobiliaria X" in msg
    assert "alerta_70" in msg
    assert "7" in msg and "10" in msg
