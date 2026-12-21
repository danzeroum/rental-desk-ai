"""Contrato `AtribuicaoTurismoV1` da ponte cross-container (D136). Puro, sem I/O.

O `assistente-certo-turismo` (outro contêiner, outro repositório) avisa o que aconteceu depois
que o hóspede saiu da Tela-Ponte do quarto para o WhatsApp do parceiro curado. O corpo é Zero-PII
por construção: só identificadores opacos em formato fechado, um tipo de evento em lista fechada,
o instante e, opcionalmente, o valor estimado em centavos (`int`, regra de dinheiro do produto).

- `placement_id`: 12 hex, o mesmo da origem assinada (`curadoria.placement_id`).
- `partner_link_id`: 8 hex, o prefixo do vínculo na origem assinada.
- `event_id`: chave de idempotência do emissor; reenvio do mesmo id não tem efeito.
- `trace_id`: rastreio de ponta a ponta (logs dos dois lados).

Meritocracia (3ª trava da curadoria): `handoff_missed` soma uma falha seguida e pausa o cartão ao
atingir o limite do vínculo; `partner_claimed` zera a sequência. Despausar é sempre do gestor.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any, Final

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt

from app.domain.telemetria_qr import EventoQR

RULE_VERSION: Final = "atribuicao-turismo-v1"
SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"
VALOR_MAXIMO_CENTS: Final = 100_000_000
TOLERANCIA_FUTURO: Final = timedelta(minutes=5)
ID_OPACO: Final = r"^[A-Za-z0-9_-]{8,64}$"

IdOpaco = Annotated[str, Field(pattern=ID_OPACO)]


class TipoEvento(StrEnum):
    WHATSAPP_HANDOFF_STARTED = "whatsapp_handoff_started"
    PARTNER_CLAIMED = "partner_claimed"
    BOOKING_CONFIRMED = "booking_confirmed"
    HANDOFF_MISSED = "handoff_missed"


TELEMETRIA: Final = {
    TipoEvento.PARTNER_CLAIMED: EventoQR.PARTNER_CLAIMED,
    TipoEvento.BOOKING_CONFIRMED: EventoQR.BOOKING_CONFIRMED,
}
"""Só estes viram telemetria de Descoberta. `whatsapp_handoff_started` já é contado pelo servidor
no `/go/parceiro` (contar de novo inflaria o funil) e `handoff_missed` é sinal de SLA, não de
funil: os dois ficam só no livro de idempotência (`atribuicao_eventos`)."""


class AtribuicaoTurismoV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)

    event_id: IdOpaco
    placement_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    partner_link_id: str = Field(pattern=r"^[0-9a-f]{8}$")
    event_type: TipoEvento
    occurred_at: AwareDatetime
    trace_id: IdOpaco
    origin_tenant_id: uuid.UUID | None = None
    estimated_value_cents: StrictInt | None = Field(default=None, ge=0, le=VALOR_MAXIMO_CENTS)


def no_futuro(evento: AtribuicaoTurismoV1, agora: datetime) -> bool:
    """Relógio do emissor adiantado além da tolerância: recusado (fail-closed)."""
    return evento.occurred_at - agora > TOLERANCIA_FUTURO


@dataclass(frozen=True)
class EstadoSla:
    streak: int
    pausado: bool


def sla_apos(tipo: TipoEvento, atual: EstadoSla, limite: int) -> EstadoSla:
    """Efeito de um evento **novo** (já deduplicado) na 3ª trava."""
    if tipo is TipoEvento.HANDOFF_MISSED:
        streak = atual.streak + 1
        return EstadoSla(streak, atual.pausado or streak >= limite)
    if tipo is TipoEvento.PARTNER_CLAIMED:
        return EstadoSla(0, atual.pausado)
    return atual


def json_schema() -> dict[str, Any]:
    """Contrato publicado para o emissor (JSON Schema Draft 2020-12)."""
    return {"$schema": SCHEMA_DIALECT, **AtribuicaoTurismoV1.model_json_schema()}
