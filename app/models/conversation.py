"""Hóspedes, conversas, mensagens, extrações, buscas e passagens ao corretor."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, TenantScoped, Timestamped, UuidPk, check_in
from app.models.enums import (
    ConversationStatus,
    Direction,
    HandoffOutcome,
    HandoffStatus,
    MessageKind,
    MessageOrigin,
    values,
)

INITIAL_STATE_SQL = text(
    """'{"slots": {"check_in": null, "check_out": null, "guests": null,
    "budget_max_cents": null, "neighborhood": null, "required": [], "pets": null},
    "last_offered": [], "pending_questions": [], "clarification_attempts": 0,
    "language": "pt"}'::jsonb"""
)


class Contact(TenantScoped, Timestamped, Base):
    """Hóspede. Só o mínimo (SPEC, seção 9); anonimizado após a retenção."""

    __tablename__ = "contact"
    __table_args__ = (
        UniqueConstraint("tenant_id", "phone_e164"),
        CheckConstraint("channel IN ('whatsapp', 'telegram', 'web')", name="channel"),
        Index(
            "uq_contact_channel_user",
            "tenant_id",
            "channel_id",
            "external_user_id",
            unique=True,
            postgresql_where=text("external_user_id IS NOT NULL"),
        ),
    )

    id: Mapped[UuidPk]
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    """WhatsApp. `None` depois de anonimizado (RF21 / retenção) ou em outro canal."""
    channel: Mapped[str] = mapped_column(String(20), server_default="whatsapp")
    """Canal por onde o hóspede fala (D061); a resposta volta pelo mesmo."""
    channel_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant_channel.id", ondelete="SET NULL")
    )
    external_user_id: Mapped[str | None] = mapped_column(String(64))
    """Telegram: `chat.id` do chat privado. `None` depois de anonimizado."""
    profile_name: Mapped[str | None] = mapped_column(String(120))
    opted_out_at: Mapped[datetime | None]
    """RF21: "PARAR" → sem atendimento automático para este número."""
    anonymized_at: Mapped[datetime | None]


class Conversation(TenantScoped, Timestamped, Base):
    __tablename__ = "conversation"
    __table_args__ = (
        CheckConstraint(check_in("status", values(ConversationStatus)), name="status"),
        Index("ix_conversation_contact", "tenant_id", "contact_id", "last_message_at"),
    )

    id: Mapped[UuidPk]
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contact.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(20), server_default=ConversationStatus.ASSISTANT)
    state_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=INITIAL_STATE_SQL)
    muted_until: Mapped[datetime | None]
    """RF11: corretor assumiu; assistente mudo até este instante. No modo comercial (D130) é o
    `bot_paused_until` do Takeover humano."""
    paused_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    """D130: quem pausou o bot nesta conversa (`None` = o próprio atendimento, ao passar)."""
    last_inbound_at: Mapped[datetime | None]
    """D130: última mensagem do cliente (janela de 24 h da Cloud API), gravada pelo processador
    do modo comercial antes da retomada automática."""
    privacy_notice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("privacy_notice.id", ondelete="RESTRICT")
    )
    """RF02: versão do aviso de privacidade enviada na 1ª resposta."""
    first_inbound_at: Mapped[datetime | None]
    first_response_at: Mapped[datetime | None]
    last_message_at: Mapped[datetime | None]


class Message(TenantScoped, Base):
    __tablename__ = "message"
    __table_args__ = (
        CheckConstraint(check_in("direction", values(Direction)), name="direction"),
        CheckConstraint(check_in("kind", values(MessageKind)), name="kind"),
        CheckConstraint(check_in("origin", values(MessageOrigin)), name="origin"),
        CheckConstraint(
            "delivery_status IS NULL OR delivery_status IN "
            "('sent', 'delivered', 'read', 'failed', 'simulated')",
            name="delivery_status",
        ),
        Index(
            "ix_message_delivery_failed",
            "tenant_id",
            "delivery_status_at",
            postgresql_where=text("delivery_status = 'failed'"),
        ),
        Index(
            "ix_message_unprocessed",
            "conversation_id",
            "created_at",
            postgresql_where=text("direction = 'in' AND processed_at IS NULL"),
        ),
        Index(
            "uq_message_external_id",
            "tenant_id",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
        Index("ix_message_conversation", "conversation_id", "created_at"),
        Index(
            "uq_message_client_id",
            "tenant_id",
            "client_id",
            unique=True,
            postgresql_where=text("client_id IS NOT NULL"),
        ),
    )

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE")
    )
    direction: Mapped[str] = mapped_column(String(3))
    kind: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str | None] = mapped_column(String(128))
    """ID da Cloud API; único por tenant (RF01: repetido é processado uma vez)."""
    body: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str | None] = mapped_column(Text)
    media_ref: Mapped[str | None] = mapped_column(Text)
    """Referência temporária do áudio; apagada após a transcrição (SPEC, seção 9)."""
    sent_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    external_timestamp: Mapped[datetime | None]
    origin: Mapped[str] = mapped_column(String(20), server_default=MessageOrigin.GUEST.value)
    processed_at: Mapped[datetime | None]
    """Entrada já tratada pelo pipeline (lote do debounce)."""
    processing_started_at: Mapped[datetime | None]
    """Reserva do worker que está respondendo (idempotência do turno, D057)."""
    delivery_status: Mapped[str | None] = mapped_column(String(12))
    """Saída: último status informado pela Meta (sent, delivered, read, failed), ou `simulated`
    (resposta a telefone do simulador, nunca enviada à Meta)."""
    delivery_status_at: Mapped[datetime | None]
    delivery_error_code: Mapped[int | None]
    delivery_error: Mapped[str | None] = mapped_column(String(200))
    client_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    """D098: UUID gerado pelo app no envio; repetir o mesmo devolve a mesma mensagem."""
    created_at: Mapped[CreatedAt]


class Intent(TenantScoped, Base):
    """JSON da extração (validado contra o esquema) de um lote de mensagens."""

    __tablename__ = "intent"

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE"), index=True
    )
    schema_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]


class SearchResult(TenantScoped, Base):
    __tablename__ = "search_result"

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE"), index=True
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_snapshot.id", ondelete="RESTRICT")
    )
    query: Mapped[dict[str, Any]] = mapped_column(JSONB)
    results: Mapped[list[Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]


class Handoff(TenantScoped, Timestamped, Base):
    """Passagem ao corretor (RF10-RF12, RF17, RF29)."""

    __tablename__ = "handoff"
    __table_args__ = (
        CheckConstraint(check_in("status", values(HandoffStatus)), name="status"),
        CheckConstraint(
            f"outcome IS NULL OR {check_in('outcome', values(HandoffOutcome))}", name="outcome"
        ),
        CheckConstraint("status <> 'assumed' OR assumed_at IS NOT NULL", name="assumed_recorded"),
        CheckConstraint(
            "assumed_via IS NULL OR assumed_via IN ('whatsapp', 'panel', 'echo')",
            name="assumed_via",
        ),
        Index("ix_handoff_queue", "tenant_id", "status", "created_at"),
        Index(
            "ix_handoff_pending",
            "status",
            "clock_started_at",
            postgresql_where=text("status = 'open'"),
        ),
    )

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE"), index=True
    )
    reason: Mapped[str] = mapped_column(String(40))
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), server_default=HandoffStatus.OPEN.value)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    assigned_at: Mapped[datetime | None]
    assumed_at: Mapped[datetime | None]
    assumed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    clock_started_at: Mapped[datetime | None]
    """Início da contagem do escalonamento (abertura do plantão, se criada fora do horário)."""
    notified_at: Mapped[datetime | None]
    """Último aviso ao corretor (rodízio a cada 10 min comerciais)."""
    notify_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    manager_alerted_at: Mapped[datetime | None]
    """RF12: alerta ao gestor e ao operador aos 15 min comerciais."""
    guest_notified_at: Mapped[datetime | None]
    """RF12: mensagem ao hóspede aos 60 min comerciais (ou fora do horário, na criação)."""
    assumed_via: Mapped[str | None] = mapped_column(String(20))
    """whatsapp ("responda 1") | panel | echo (só se a coexistência for comprovada)."""
    callback_phone: Mapped[str | None] = mapped_column(String(20))
    """D083: WhatsApp/telefone que o cliente do chat do site ou do Telegram deixou só para o
    retorno do corretor (E.164). Sai na retenção e na exclusão do titular."""
    callback_phone_at: Mapped[datetime | None]
    outcome: Mapped[str | None] = mapped_column(String(20))
    outcome_at: Mapped[datetime | None]
    outcome_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(Text)


class ConversationMedia(TenantScoped, Base):
    """D101: imagem enviada pela equipe numa conversa. O arquivo fica no `MediaStorage` (fora
    do banco, sem URL pública); aqui ficam a chave, o tipo, o tamanho, o hash e o prazo de
    retenção. Expurgada (`purged_at`), a linha fica e a conversa mostra o aviso."""

    __tablename__ = "conversation_media"
    __table_args__ = (
        CheckConstraint("mime_type IN ('image/jpeg', 'image/png', 'image/webp')", name="mime_type"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("uq_conversation_media_message", "message_id", unique=True),
        Index(
            "ix_conversation_media_due",
            "tenant_id",
            "expires_at",
            postgresql_where=text("purged_at IS NULL"),
        ),
    )

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE")
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("message.id", ondelete="CASCADE")
    )
    storage_key: Mapped[str] = mapped_column(String(200))
    mime_type: Mapped[str] = mapped_column(String(20))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[CreatedAt]
