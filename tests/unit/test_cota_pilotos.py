"""Motor de cota em inteiros sobre btv-meter (PR B): política, escada, idempotência e telemetria
Zero-PII — roda sem banco e sem rede."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from btv_meter.models import UsageEvent
from pydantic import ValidationError

from app.domain import cota_pilotos as cp

AGORA = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def test_micros_exatos_e_arredondamento_half_up() -> None:
    assert cp.micros_brl(Decimal("0.123456")) == 123456
    assert cp.micros_brl(Decimal("0.0000005")) == 1  # metade arredonda para cima
    assert cp.micros_brl(None) == 0
    assert cp.brl_de_micros(123456) == Decimal("0.123456")
    assert cp.micros_brl(Decimal("999999999999.999999")) < 2**63


def test_teto_deriva_faixas_70_90_100_por_cento() -> None:
    limites = cp.LimitesPiloto.com_teto_brl(Decimal("1000.00"))
    assert limites.custo_mes_micros_warn == 700_000_000
    assert limites.custo_mes_micros_throttle == 900_000_000
    assert limites.custo_mes_micros_hard == 1_000_000_000
    limites.valida()


def test_limites_inconsistentes_sao_rejeitados() -> None:
    with pytest.raises(ValueError):
        cp.LimitesPiloto(llm_warn=100, llm_throttle=50, llm_hard=150).valida()


def test_politica_tem_tres_metricas_e_hash_deterministico() -> None:
    politica = cp.montar_politica(cp.LimitesPiloto.com_teto_brl(Decimal("100.00")))
    assert len(politica.rules) == 3
    h1, h2 = politica.policy_hash(), politica.policy_hash()
    assert h1 == h2 and len(h1) == 64
    regra_llm = next(r for r in politica.rules if r.metric_name == cp.METRIC_LLM_TURNS)
    assert regra_llm.warn_threshold < regra_llm.throttle_threshold <= regra_llm.hard_limit


def test_escada_aviso_desaceleracao_bloqueio_por_unidades() -> None:
    politica = cp.montar_politica(cp.LimitesPiloto())
    casos = [(79, "allow"), (80, "warn"), (120, "throttle"), (151, "block")]
    for atual, esperado in casos:
        decisoes = cp.decidir_cota(
            politica,
            tenant_ref="tenant:teste",
            unidades={cp.METRIC_LLM_TURNS: (atual, 0)},
            agora=AGORA,
        )
        assert decisoes[cp.METRIC_LLM_TURNS].action == esperado
        assert decisoes[cp.METRIC_LLM_TURNS].projected_usage == atual


def test_orcamento_estourado_forca_bloqueio_d6() -> None:
    limites = cp.LimitesPiloto.com_teto_brl(Decimal("1000.00"))
    politica = cp.montar_politica(limites)
    decisoes = cp.decidir_cota(
        politica,
        tenant_ref="tenant:teste",
        unidades={cp.METRIC_LLM_TURNS: (10, 1)},
        custos={cp.METRIC_LLM_TURNS: (950_000_000, 60_000_000)},  # 950 + 60 > 1000 reais
        agora=AGORA,
    )
    assert decisoes[cp.METRIC_LLM_TURNS].action == "block"
    assert decisoes[cp.METRIC_LLM_TURNS].budget_exceeded is True
    assert cp.houve_bloqueio(decisoes) is True


def test_repeticao_produz_as_mesmas_decisoes_puro() -> None:
    politica = cp.montar_politica(cp.LimitesPiloto())
    primeira = cp.decidir_cota(
        politica,
        tenant_ref="tenant:a",
        unidades={cp.METRIC_OUTBOUND: (90, 0)},
        agora=AGORA,
    )
    segunda = cp.decidir_cota(
        politica,
        tenant_ref="tenant:a",
        unidades={cp.METRIC_OUTBOUND: (90, 0)},
        agora=AGORA,
    )
    assert primeira[cp.METRIC_OUTBOUND].action == segunda[cp.METRIC_OUTBOUND].action == "throttle"


def test_nivel_escada_pega_o_pior_caso() -> None:
    politica = cp.montar_politica(cp.LimitesPiloto())
    decisoes = cp.decidir_cota(
        politica,
        tenant_ref="tenant:x",
        unidades={
            cp.METRIC_LLM_TURNS: (10, 0),  # allow
            cp.METRIC_OUTBOUND: (90, 0),  # throttle
        },
        agora=AGORA,
    )
    assert cp.nivel_escada(decisoes) == "throttle"


def test_telemetria_semanal_agrega_so_metadata_zeropi() -> None:
    eventos = [
        {
            "tenant_ref": "t1",
            "metric_name": cp.METRIC_LLM_TURNS,
            "quantity": 10,
            "cost_micros": 1234,
        },
        {"tenant_ref": "t1", "metric_name": cp.METRIC_OUTBOUND, "quantity": 5, "cost_micros": 0},
        {
            "tenant_ref": "t2",
            "metric_name": cp.METRIC_LLM_TURNS,
            "quantity": 3,
            "cost_micros": 900,
        },
        {
            "tenant_ref": "t3",
            "metric_name": cp.METRIC_COST_MICROS,
            "quantity_total": 2,
            "cost_micros_total": 50,
        },
    ]
    resumo = cp.resumo_operacional_zeropi(eventos, inicio=AGORA, fim=AGORA)
    assert resumo["totais"][cp.METRIC_LLM_TURNS] == 13
    assert resumo["totais"][cp.METRIC_OUTBOUND] == 5
    assert resumo["totais"][cp.METRIC_COST_MICROS] == 2184
    tenants = [linha["tenant_ref"] for linha in resumo["por_tenant"]]
    assert tenants == sorted(tenants)


def test_resumo_serializavel_e_sem_campos_de_conteudo() -> None:
    resumo = cp.resumo_operacional_zeropi([], inicio=AGORA, fim=AGORA)
    json.dumps(resumo)
    assert "conteudo" not in str(resumo).lower()
    assert resumo["versao"] == "zeropi.cota.v1"


def test_float_no_caminho_de_custos_e_rejeitado_pelo_modelo() -> None:
    with pytest.raises(ValidationError):
        UsageEvent.model_validate(
            {
                "schema_version": "btv.meter.usage.v1",
                "tenant_ref": "t1",
                "metric_name": "cost_micros",
                "unit": "cost_micros",
                "quantity": 1,
                "cost_micros": 12.5,
                "idempotency_key": "k1",
                "occurred_at": "2026-12-25T12:00:00Z",
            }
        )
