"""Unit economics do LLM em BRL e o disjuntor do teto mensal (D135). Puro, sem I/O.

- `cost_brl` é `Decimal` com 6 casas (`NUMERIC(12,6)`): custo de infraestrutura em frações de
  centavo. Exceção registrada na D135 à regra "dinheiro em centavos (int)", que continua valendo
  para todo valor voltado ao cliente.
- O preço por milhão de tokens vem do ambiente (`LLM_PRECO_BRL_POR_MTOK_ENTRADA/SAIDA`). Sem preço,
  o custo fica nulo (lacuna honesta no Pulso) e o disjuntor não dispara: nada é inventado.
- Disjuntor: gasto do mês (America/Sao_Paulo) ≥ `cost_cap_monthly_brl` → só o LLM pausa; a
  Tela-Ponte não chama IA e nunca sai do ar.
- Alerta preventivo (D139): a partir de 70% do teto, o Pulso mostra `alerta_70`. Sem tabela de
  preço, o estado é `sem_preco` (nem alerta nem pausa: o gasto em reais é desconhecido).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import TIMEZONE

RULE_VERSION: Final = "custo-llm-v1"
SEIS_CASAS: Final = Decimal("0.000001")
MILHAO: Final = Decimal(1_000_000)
ALERTA_FRACAO: Final = Decimal("0.70")
MOTIVO_TETO: Final = "llm_cost_cap"
"""Marca do turno pausado por teto de custo (≠ `llm_unavailable`, que é falha do provedor)."""


@dataclass(frozen=True)
class PrecoModelo:
    entrada_por_mtok: Decimal
    saida_por_mtok: Decimal


class EventoCusto(BaseModel):
    """Uma linha de `cost_events`: um turno com chamada ao LLM. Sem texto, sem pessoa."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str = Field(min_length=1, max_length=32)
    model: str | None = Field(default=None, max_length=80)
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    cost_brl: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=6)
    trace_id: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=64)
    is_test_drive: bool = False
    rule_version: str = RULE_VERSION


def preco(entrada: Decimal | None, saida: Decimal | None) -> PrecoModelo | None:
    """Só com os dois preços configurados; meio preço não vira custo."""
    if entrada is None or saida is None:
        return None
    return PrecoModelo(entrada, saida)


def custo_brl(tokens_in: int, tokens_out: int, tabela: PrecoModelo | None) -> Decimal | None:
    if tabela is None:
        return None
    bruto = (
        Decimal(max(tokens_in, 0)) * tabela.entrada_por_mtok
        + Decimal(max(tokens_out, 0)) * tabela.saida_por_mtok
    ) / MILHAO
    return bruto.quantize(SEIS_CASAS, rounding=ROUND_HALF_UP)


def inicio_do_mes(agora: datetime) -> datetime:
    """Primeiro instante do mês corrente no fuso de São Paulo (com fuso, para o SQL)."""
    local = agora.astimezone(TIMEZONE)
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def teto_atingido(gasto_mes: Decimal, teto: Decimal | None) -> bool:
    """Sem teto configurado, nunca pausa. Atingir já pausa (≥)."""
    return teto is not None and gasto_mes >= teto


class EstadoTeto(StrEnum):
    SEM_TETO = "sem_teto"
    SEM_PRECO = "sem_preco"
    ABAIXO = "abaixo"
    ALERTA_70 = "alerta_70"
    ATINGIDO = "atingido"


def estado_teto(gasto_mes: Decimal, teto: Decimal | None, *, preco_configurado: bool) -> EstadoTeto:
    """Estado honesto do teto: sem preço, o gasto em reais é desconhecido (nunca estimado)."""
    if teto is None:
        return EstadoTeto.SEM_TETO
    if not preco_configurado:
        return EstadoTeto.SEM_PRECO
    if teto_atingido(gasto_mes, teto):
        return EstadoTeto.ATINGIDO
    return EstadoTeto.ALERTA_70 if gasto_mes >= teto * ALERTA_FRACAO else EstadoTeto.ABAIXO
