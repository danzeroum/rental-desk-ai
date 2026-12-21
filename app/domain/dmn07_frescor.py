"""DMN-07 · Frescor da disponibilidade do parceiro curado (D135). Puro, sem I/O.

Política de acerto **U** (única): uma linha vale para cada entrada.

| # | `last_freshness_at`          | Saída                                                   |
|---|------------------------------|---------------------------------------------------------|
| 1 | nulo                         | sob consulta humana; sem cotação automática; handoff    |
| 2 | no futuro além da tolerância | sob consulta humana (relógio suspeito, fail-closed)     |
| 3 | idade ≤ 24 h                 | agenda conferida; cotação determinística liberada       |
| 4 | idade > 24 h (24 h 1 min já) | sob consulta humana; sem cotação automática; handoff    |

A fonte do frescor é o iCal do parceiro ou o comando "OK HOJE"/"AGENDA OK" no WhatsApp (D136,
`frescor_comando` e `workers/frescor_parceiro`); o LLM nunca decide frescor, tarifa ou
disponibilidade (CLAUDE.md, regra 1).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Final

from pydantic import AwareDatetime, BaseModel, ConfigDict

RULE_VERSION: Final = "dmn-07-v1"
JANELA: Final = timedelta(hours=24)
TOLERANCIA_RELOGIO: Final = timedelta(minutes=5)
SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"


class Selo(StrEnum):
    CONFERIDA = "agenda_conferida"
    SOB_CONSULTA = "sob_consulta_humana"


class Rota(StrEnum):
    COTACAO = "cotacao_deterministica"
    HANDOFF = "handoff_humano"


SELO_ROTULO: Final = {
    Selo.CONFERIDA: "Agenda conferida nas últimas 24 h",
    Selo.SOB_CONSULTA: "Sob consulta humana",
}


class EntradaFrescor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    last_freshness_at: AwareDatetime | None
    agora: AwareDatetime


class SaidaFrescor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    regra: int
    freshness_ok: bool
    cotacao_automatica: bool
    selo: Selo
    rota: Rota
    rule_version: str = RULE_VERSION


def _saida(regra: int, ok: bool) -> SaidaFrescor:
    return SaidaFrescor(
        regra=regra, freshness_ok=ok, cotacao_automatica=ok,
        selo=Selo.CONFERIDA if ok else Selo.SOB_CONSULTA, rota=Rota.COTACAO if ok else Rota.HANDOFF,
    )  # fmt: skip


def avaliar(entrada: EntradaFrescor) -> SaidaFrescor:
    if entrada.last_freshness_at is None:
        return _saida(1, ok=False)
    idade = entrada.agora - entrada.last_freshness_at
    if idade < -TOLERANCIA_RELOGIO:
        return _saida(2, ok=False)
    return _saida(3, ok=True) if idade <= JANELA else _saida(4, ok=False)


def fresco(last_freshness_at: datetime | None, agora: datetime) -> bool:
    return avaliar(EntradaFrescor(last_freshness_at=last_freshness_at, agora=agora)).freshness_ok


def json_schemas() -> dict[str, dict[str, Any]]:
    """Contratos da tabela em JSON Schema Draft 2020-12 (entrada e saída)."""
    return {
        nome: {"$schema": SCHEMA_DIALECT, **modelo.model_json_schema()}
        for nome, modelo in (("entrada", EntradaFrescor), ("saida", SaidaFrescor))
    }
