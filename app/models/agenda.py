"""Agenda de visitas (D085): recurso com agenda, regras de disponibilidade e agendamentos.

Genérico de propósito: hoje o recurso é o corretor e o agendamento é a visita a um imóvel;
outros segmentos usam as mesmas tabelas (profissional, sala) sem mudar o motor. RLS como as
demais tabelas de negócio. Nenhum dado pessoal do cliente aqui: o agendamento aponta para a
conversa e a passagem, que já seguem a retenção e os direitos do titular.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.agenda import BOOKING_STATUSES
from app.models.base import Base, TenantScoped, Timestamped, UuidPk, check_in

RESOURCE_KINDS = ("broker",)
RULE_KINDS = ("weekly", "block")


class Resource(TenantScoped, Timestamped, Base):
    """Quem tem agenda. Corretor: ligado ao vínculo dele na imobiliária."""

    __tablename__ = "resource"
    __table_args__ = (
        CheckConstraint(check_in("kind", RESOURCE_KINDS), name="kind"),
        Index(
            "uq_resource_member",
            "tenant_id",
            "member_id",
            unique=True,
            postgresql_where=text("member_id IS NOT NULL"),
        ),
    )

    id: Mapped[UuidPk]
    kind: Mapped[str] = mapped_column(String(20), server_default="broker")
    member_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant_member.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    ical_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    """Hash do token do link de assinatura (iCal só leitura); o token em si não é guardado. O
    link chega sem imobiliária: a rota global (`tenant_route`, canal `ical`) diz qual é."""


class AvailabilityRule(TenantScoped, Timestamped, Base):
    """`weekly`: turno semanal do recurso (substitui a escala de plantão quando existir).
    `block`: indisponível num intervalo — do corretor (folga) ou do imóvel (chave única,
    inquilino no local)."""

    __tablename__ = "availability_rule"
    __table_args__ = (
        CheckConstraint(check_in("kind", RULE_KINDS), name="kind"),
        CheckConstraint(
            "kind <> 'weekly' OR (resource_id IS NOT NULL AND weekday BETWEEN 0 AND 6 "
            "AND start_time IS NOT NULL AND end_time IS NOT NULL AND start_time < end_time)",
            name="weekly_fields",
        ),
        CheckConstraint(
            "kind <> 'block' OR (starts_at IS NOT NULL AND ends_at IS NOT NULL "
            "AND starts_at < ends_at AND (resource_id IS NOT NULL OR property_code IS NOT NULL))",
            name="block_fields",
        ),
        Index("ix_availability_rule_resource", "tenant_id", "resource_id"),
        Index(
            "ix_availability_rule_property",
            "tenant_id",
            "property_code",
            postgresql_where=text("property_code IS NOT NULL"),
        ),
    )

    id: Mapped[UuidPk]
    kind: Mapped[str] = mapped_column(String(10))
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resource.id", ondelete="CASCADE")
    )
    property_code: Mapped[str | None] = mapped_column(String(40))
    weekday: Mapped[int | None] = mapped_column(SmallInteger)
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(String(120))
    """Motivo curto do bloqueio, para a equipe (sem dado pessoal)."""


class Booking(TenantScoped, Timestamped, Base):
    """Agendamento: `hold` (pré-agendamento com validade) → `confirmed` pelo corretor, ou
    `cancelled` / `expired`. Sobreposição no mesmo recurso ou imóvel é recusada na gravação."""

    __tablename__ = "booking"
    __table_args__ = (
        CheckConstraint(check_in("status", BOOKING_STATUSES), name="status"),
        CheckConstraint("starts_at < ends_at", name="interval"),
        CheckConstraint("status <> 'hold' OR hold_expires_at IS NOT NULL", name="hold_expiry"),
        CheckConstraint(
            "status <> 'confirmed' OR confirmed_at IS NOT NULL", name="confirmed_recorded"
        ),
        Index(
            "ix_booking_resource_active",
            "tenant_id",
            "resource_id",
            "starts_at",
            postgresql_where=text("status IN ('hold', 'confirmed')"),
        ),
        Index(
            "ix_booking_property_active",
            "tenant_id",
            "property_code",
            "starts_at",
            postgresql_where=text("status IN ('hold', 'confirmed')"),
        ),
        Index(
            "ix_booking_hold_expiry", "hold_expires_at", postgresql_where=text("status = 'hold'")
        ),
    )

    id: Mapped[UuidPk]
    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resource.id", ondelete="RESTRICT")
    )
    property_code: Mapped[str | None] = mapped_column(String(40))
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="SET NULL")
    )
    handoff_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("handoff.id", ondelete="SET NULL")
    )
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(12), server_default="hold")
    hold_expires_at: Mapped[datetime | None]
    confirmed_at: Mapped[datetime | None]
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    cancelled_at: Mapped[datetime | None]
    declined_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    """Corretor que recusou o horário (D089): conta as novas ofertas da passagem."""
    external_event_id: Mapped[str | None] = mapped_column(String(256))
    """Evento criado na agenda externa do corretor na confirmação (D089)."""


CONNECTION_PROVIDERS = ("google",)
CONNECTED = "connected"
EXPIRED_TOKEN = "expired"  # noqa: S105 - situação, não segredo
CONNECTION_STATUSES = (CONNECTED, EXPIRED_TOKEN)


class CalendarConnection(TenantScoped, Timestamped, Base):
    """Agenda externa de um corretor (D089). Tokens OAuth cifrados (`Keyring`, contexto
    `calendar:<tenant>:<recurso>`); nunca aparecem em log nem no painel."""

    __tablename__ = "calendar_connection"
    __table_args__ = (
        CheckConstraint(check_in("provider", CONNECTION_PROVIDERS), name="provider"),
        CheckConstraint(check_in("status", CONNECTION_STATUSES), name="status"),
        UniqueConstraint("tenant_id", "resource_id"),
    )

    id: Mapped[UuidPk]
    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resource.id", ondelete="CASCADE")
    )
    provider: Mapped[str] = mapped_column(String(20), server_default="google")
    calendar_id: Mapped[str] = mapped_column(String(200), server_default="primary")
    access_token_enc: Mapped[bytes] = mapped_column(LargeBinary)
    refresh_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    token_expires_at: Mapped[datetime]
    scopes: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(12), server_default=CONNECTED)
    last_ok_at: Mapped[datetime | None]
    last_error_at: Mapped[datetime | None]
    connected_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
