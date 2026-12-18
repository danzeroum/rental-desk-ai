"""Test-drive por link (D106): o link do operador e os visitantes de cada link.

`demo_link` pertence a uma imobiliária (FORCE RLS). Fora da sessão da imobiliária, a linha só
aparece para um operador ativo ou para quem traz o hash do token (`app.demo_token_hash`,
ver `app/core/rls.py:token_session`). A aplicação não apaga links: revogar e vencer só apagam
as conversas dos visitantes e marcam `purged_at`.

`demo_visitor` guarda o telefone fictício de cada visitante, para o expurgo saber exatamente o
que é daquele link. Isolada por imobiliária.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, TenantScoped, UuidPk, check_in

LINK_MODES = ("cliente", "apresentacao")


class DemoLink(TenantScoped, Base):
    """Guarda o SHA-256 do token, nunca o token."""

    __tablename__ = "demo_link"
    __table_args__ = (
        CheckConstraint("revoked_at IS NULL OR revoked_at >= created_at", name="revocation_order"),
        CheckConstraint(check_in("mode", LINK_MODES), name="mode"),
        CheckConstraint("max_messages BETWEEN 1 AND 2000", name="max_messages_range"),
        CheckConstraint("messages_used BETWEEN 0 AND max_messages", name="messages_used_range"),
        CheckConstraint("tenant_id IS NOT NULL OR purged_at IS NOT NULL", name="tenant_or_legacy"),
    )

    id: Mapped[UuidPk]
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(  # type: ignore[assignment]
        UUID(as_uuid=True), ForeignKey("tenant.id", ondelete="RESTRICT"), index=True,
        nullable=True,
    )  # fmt: skip
    """Nulo só nos links do kit antigo (D045), migrados já vencidos e expurgados."""
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(120))
    """Para quem o link foi enviado (ex.: "visita à Imobiliária X"). Sem telefone nem e-mail."""
    mode: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[datetime]
    max_messages: Mapped[int] = mapped_column(Integer)
    messages_used: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    """Cota compartilhada por todos os visitantes, consumida num único UPDATE atômico."""
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_at: Mapped[CreatedAt]
    revoked_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    visits: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    purged_at: Mapped[datetime | None]
    """Conversas dos visitantes apagadas (revogação ou vencimento)."""
    summary_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """Resumo executivo congelado no expurgo (D119); `None` em link aberto ou expurgado antes."""


class DemoVisitor(TenantScoped, Base):
    """Um telefone fictício por visitante; "Recomeçar" troca o telefone (linha nova)."""

    __tablename__ = "demo_visitor"
    __table_args__ = (
        UniqueConstraint("tenant_id", "phone_e164"),
        Index("ix_demo_visitor_cookie_hash", "cookie_hash"),
    )

    id: Mapped[UuidPk]
    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("demo_link.id", ondelete="CASCADE"), index=True
    )
    cookie_hash: Mapped[str] = mapped_column(String(64))
    phone_e164: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[CreatedAt]
    replaced_at: Mapped[datetime | None]
    """Visitante apertou "Recomeçar": este telefone deixa de valer para o cookie."""
