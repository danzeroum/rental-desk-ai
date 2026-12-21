"""Modo `unidade_quarto`, curadoria de parceiros, telemetria limpa e custos do LLM (D135).

- `unidades`: QR dentro da casa ou do quarto, com token não enumerável; Wi-Fi cifrado em repouso
  (`DATA_ENCRYPTION_KEYS`, contexto por unidade). Editável pelo gestor, sem reimprimir o QR.
- `partner_curated_links`: as 3 travas (`active`, `freshness_ok`, `sla_auto_paused`), faixa em
  centavos, tags fechadas.
- As trilhas guardam `unidade_id`/`partner_link_id` sem chave estrangeira: o evento sobrevive ao
  vínculo desligado e o append-only não depende de ação em cascata.
- `qr_telemetry_events` e `cost_events`: trilhas **append-only** (a aplicação só insere e lê; o
  expurgo de 180 dias, D048, roda no scheduler com o papel de operações). Sem IP, User-Agent,
  pessoa ou texto: só categorias, ids opacos e números.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.atribuicao import TipoEvento
from app.domain.curadoria import ModoPassagem, Tag
from app.domain.telemetria_qr import EventoQR, Funil
from app.models.base import Base, CreatedAt, TenantScoped, Timestamped, UuidPk, check_in
from app.models.enums import values

TAGS_JSON = "jsonb_typeof(tags) = 'array'"


class Unidade(TenantScoped, Timestamped, Base):
    __tablename__ = "unidades"
    __table_args__ = (
        CheckConstraint("token ~ '^[A-Za-z0-9_-]{22}$'", name="token_formato"),
        CheckConstraint("jsonb_typeof(regras_json) = 'array'", name="regras_lista"),
        Index("uq_unidades_token", "tenant_id", "token", unique=True),
        Index(
            "uq_unidades_ref_ativa", "tenant_id", "property_ref", unique=True,
            postgresql_where=text("property_ref IS NOT NULL AND ativo"),
        ),
    )  # fmt: skip

    id: Mapped[UuidPk]
    nome_interno: Mapped[str] = mapped_column(String(60))
    """Só para a equipe ("Suíte 3", "Casa da praia"); nunca aparece na página pública."""
    property_ref: Mapped[str | None] = mapped_column(String(20))
    token: Mapped[str] = mapped_column(String(22))
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    wifi_ssid: Mapped[str | None] = mapped_column(String(32))
    wifi_senha_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    checkout: Mapped[str | None] = mapped_column(String(5))
    regras_json: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    telefone_recepcao: Mapped[str | None] = mapped_column(String(13))


class PartnerCuratedLink(TenantScoped, Timestamped, Base):
    __tablename__ = "partner_curated_links"
    __table_args__ = (
        CheckConstraint(TAGS_JSON, name="tags_lista"),
        CheckConstraint(
            "faixa_min_cents >= 0 AND faixa_max_cents >= faixa_min_cents", name="faixa"
        ),
        CheckConstraint("missed_handoffs_streak >= 0", name="streak"),
        CheckConstraint("sla_miss_threshold BETWEEN 1 AND 20", name="sla_threshold"),
        CheckConstraint("whatsapp ~ '^[0-9]{10,13}$'", name="whatsapp_formato"),
        CheckConstraint("numero BETWEEN 1 AND 99", name="numero_faixa"),
        CheckConstraint(check_in("handoff_mode", values(ModoPassagem)), name="handoff_mode"),
        CheckConstraint("ical_consecutive_failures >= 0", name="ical_falhas"),
        Index(
            "uq_partner_curated_links_nome_ativo", "tenant_id", text("lower(nome)"), unique=True,
            postgresql_where=text("active"),
        ),
        Index("uq_partner_curated_links_numero", "tenant_id", "numero", unique=True),
        Index(
            "ix_partner_curated_links_ical", "tenant_id",
            postgresql_where=text("ical_url_enc IS NOT NULL"),
        ),
    )  # fmt: skip

    id: Mapped[UuidPk]
    nome: Mapped[str] = mapped_column(String(80))
    descricao: Mapped[str] = mapped_column(String(200), server_default="")
    condicao: Mapped[str] = mapped_column(String(120), server_default="")
    tags: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    faixa_min_cents: Mapped[int] = mapped_column(Integer)
    faixa_max_cents: Mapped[int] = mapped_column(Integer)
    whatsapp: Mapped[str] = mapped_column(String(13))
    ordem: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    freshness_ok: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    last_freshness_at: Mapped[datetime | None]
    sla_auto_paused: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    missed_handoffs_streak: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    sla_miss_threshold: Mapped[int] = mapped_column(Integer, server_default=text("3"))
    numero: Mapped[int] = mapped_column(SmallInteger)
    """Número do parceiro no painel e no comando `AGENDA OK <n>` (D136); não muda ao editar."""
    handoff_mode: Mapped[str] = mapped_column(
        String(20), server_default=ModoPassagem.WHATSAPP_EXTERNO.value
    )
    ical_url_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    """Link iCal do parceiro, cifrado (costuma ter token); nunca vai para log nem para a tela."""
    ical_url_hint: Mapped[str | None] = mapped_column(String(80))
    ical_last_attempt_at: Mapped[datetime | None]
    ical_last_success_at: Mapped[datetime | None]
    ical_consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"))

    def tags_validas(self) -> tuple[Tag, ...]:
        return tuple(Tag(t) for t in self.tags if t in {x.value for x in Tag})


class QrTelemetryEvent(TenantScoped, Base):
    __tablename__ = "qr_telemetry_events"
    __table_args__ = (
        CheckConstraint(check_in("funil", values(Funil)), name="funil"),
        CheckConstraint(check_in("evento", values(EventoQR)), name="evento"),
        Index("uq_qr_telemetry_events_idem", "tenant_id", "idempotency_key", unique=True),
        Index("ix_qr_telemetry_events_tenant_quando", "tenant_id", "occurred_at"),
        Index("ix_qr_telemetry_events_quando", "occurred_at"),
    )

    id: Mapped[UuidPk]
    occurred_at: Mapped[CreatedAt]
    funil: Mapped[str] = mapped_column(String(10))
    evento: Mapped[str] = mapped_column(String(32))
    unidade_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    partner_link_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    trace_id: Mapped[str] = mapped_column(String(64))
    rule_version: Mapped[str] = mapped_column(String(32))


class CostEvent(TenantScoped, Base):
    __tablename__ = "cost_events"
    __table_args__ = (
        CheckConstraint("cost_brl IS NULL OR cost_brl >= 0", name="custo_nao_negativo"),
        CheckConstraint("latency_ms IS NULL OR latency_ms >= 0", name="latencia_nao_negativa"),
        CheckConstraint("tokens_in >= 0 AND tokens_out >= 0", name="tokens_nao_negativos"),
        Index("uq_cost_events_idem", "tenant_id", "idempotency_key", unique=True),
        Index("ix_cost_events_tenant_quando", "tenant_id", "created_at"),
        Index("ix_cost_events_quando", "created_at"),
    )

    id: Mapped[UuidPk]
    created_at: Mapped[CreatedAt]
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(80))
    tokens_in: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    tokens_out: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    cost_brl: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    is_test_drive: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    trace_id: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    rule_version: Mapped[str] = mapped_column(String(32))


class AtribuicaoEvento(TenantScoped, Base):
    """Livro de idempotência do webhook `AtribuicaoTurismoV1` (D136): append-only, Zero-PII."""

    __tablename__ = "atribuicao_eventos"
    __table_args__ = (
        CheckConstraint(check_in("event_type", values(TipoEvento)), name="tipo"),
        CheckConstraint(
            "estimated_value_cents IS NULL OR estimated_value_cents >= 0", name="valor_nao_negativo"
        ),
        Index("uq_atribuicao_eventos_idem", "tenant_id", "event_id", unique=True),
        Index("ix_atribuicao_eventos_tenant_quando", "tenant_id", "occurred_at"),
        Index("ix_atribuicao_eventos_recebido", "created_at"),
        Index(
            "ix_atribuicao_eventos_resultado", "tenant_id", "occurred_at",
            postgresql_where=text("event_type IN ('partner_claimed', 'booking_confirmed')"),
        ),
    )  # fmt: skip

    id: Mapped[UuidPk]
    created_at: Mapped[CreatedAt]
    occurred_at: Mapped[datetime]
    event_id: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(32))
    unidade_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    partner_link_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    trace_id: Mapped[str] = mapped_column(String(64))
    estimated_value_cents: Mapped[int | None] = mapped_column(Integer)
    rule_version: Mapped[str] = mapped_column(String(32))


def tags_json(tags: tuple[Tag, ...]) -> list[Any]:
    return [t.value for t in tags]


__all__ = [
    "AtribuicaoEvento",
    "CostEvent",
    "PartnerCuratedLink",
    "QrTelemetryEvent",
    "Unidade",
    "tags_json",
]
