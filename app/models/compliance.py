"""Auditoria, aviso de privacidade, consentimentos e relatórios semanais."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.decision_ledger import ValidatorOutcome
from app.models.base import Base, CreatedAt, TenantScoped, UuidPk, check_in
from app.models.enums import ConsentPurpose, values


class AuditLog(TenantScoped, Base):
    """Trilha de auditoria: só inclusão, encadeada por hash por tenant.

    `seq`, `prev_hash`, `hash` e `created_at` são preenchidos por gatilho no banco;
    UPDATE e DELETE são recusados (SPEC, seção 7, item 9).
    """

    __tablename__ = "audit_log"
    __table_args__ = (UniqueConstraint("tenant_id", "seq"),)

    id: Mapped[UuidPk]
    seq: Mapped[int] = mapped_column(BigInteger)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    """Sem chave estrangeira: a trilha sobrevive à anonimização ou exclusão da conversa."""
    event_type: Mapped[str] = mapped_column(String(40))
    snapshot_hash: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    prev_hash: Mapped[bytes] = mapped_column(LargeBinary)
    hash: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[CreatedAt]


class PrivacyNotice(TenantScoped, Base):
    """Aviso de privacidade versionado e imutável por versão (SPEC, seção 9)."""

    __tablename__ = "privacy_notice"
    __table_args__ = (
        UniqueConstraint("tenant_id", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    id: Mapped[UuidPk]
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    published_at: Mapped[CreatedAt]


class Consent(TenantScoped, Base):
    """Opt-in de gestor/corretor para mensagens ativas no WhatsApp."""

    __tablename__ = "consent"
    __table_args__ = (
        CheckConstraint(check_in("purpose", values(ConsentPurpose)), name="purpose"),
        CheckConstraint("revoked_at IS NULL OR revoked_at >= granted_at", name="revocation_order"),
    )

    id: Mapped[UuidPk]
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    phone_e164: Mapped[str] = mapped_column(String(20))
    purpose: Mapped[str] = mapped_column(String(30))
    granted_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    evidence: Mapped[str] = mapped_column(Text)
    """Como foi dado (ex.: "aceite no painel, versão 1 do texto")."""


class WeeklyReport(TenantScoped, Base):
    """Métricas agregadas da semana, sem dados pessoais (RF18)."""

    __tablename__ = "weekly_report"
    __table_args__ = (
        UniqueConstraint("tenant_id", "period_start"),
        CheckConstraint("period_end > period_start", name="period_valid"),
    )

    id: Mapped[UuidPk]
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]


class DecisionLedger(TenantScoped, Base):
    """Livro de decisões (D123): uma linha por turno respondido, gravada depois do commit.

    Só categorias, números, códigos de imóvel do catálogo e hash do catálogo; nada de
    pessoa nem de texto. Expurgo por `created_at` (`DECISION_LEDGER_RETENTION_DAYS`).
    """

    __tablename__ = "decision_ledger"
    __table_args__ = (
        CheckConstraint(
            check_in("validator_outcome", tuple(str(o) for o in ValidatorOutcome)),
            name="validator_outcome",
        ),
        CheckConstraint(
            "elevated_event OR elevated_details IS NULL", name="details_only_when_elevated"
        ),
        CheckConstraint(
            "tokens_in >= 0 AND tokens_out >= 0 AND (latency_ms IS NULL OR latency_ms >= 0)",
            name="non_negative",
        ),
        Index("ix_decision_ledger_tenant_id_created_at", "tenant_id", text("created_at DESC")),
        Index("ix_decision_ledger_created_at", "created_at"),
    )

    id: Mapped[UuidPk]
    correlation_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[CreatedAt]
    is_test_drive: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    snapshot_version: Mapped[int | None] = mapped_column(Integer)
    catalog_hash: Mapped[str | None] = mapped_column(String(64))
    intent: Mapped[str | None] = mapped_column(String(48))
    rule_applied: Mapped[str | None] = mapped_column(String(48))
    validator_outcome: Mapped[str] = mapped_column(String(16))
    handoff_reason: Mapped[str | None] = mapped_column(String(48))
    llm_model: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    tokens_in: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    tokens_out: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    property_codes: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    elevated_event: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    elevated_details: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    """`None` vira SQL NULL (não o JSON `null`), como pede o CHECK `details_only_when_elevated`."""
