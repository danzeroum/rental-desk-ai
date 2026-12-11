"""Sessões e aparelhos do app móvel da equipe (D098).

O refresh token tem o formato `<tenant_id>.<segredo>`: o prefixo diz em qual imobiliária
procurar (RLS antes da consulta, sem papel com BYPASSRLS); o banco guarda só o hash do segredo.
Cada login abre uma família; cada renovação cria uma linha nova e marca a anterior com
`replaced_by`. Reapresentar um refresh já trocado revoga a família inteira.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, LargeBinary, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, TenantScoped, UuidPk, check_in
from app.models.enums import DevicePlatform, values


class AppSession(TenantScoped, Base):
    __tablename__ = "app_session"
    __table_args__ = (
        Index("uq_app_session_secret_hash", "secret_hash", unique=True),
        Index("ix_app_session_family", "tenant_id", "family_id"),
        Index(
            "ix_app_session_user_active",
            "tenant_id",
            "user_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[UuidPk]
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False
    )
    family_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    """Todas as renovações de um mesmo login; o `sid` do access token é este valor."""
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    revoked_at: Mapped[datetime | None]
    replaced_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[CreatedAt]
    user_agent: Mapped[str | None] = mapped_column(String(200))


class AppDevice(TenantScoped, Base):
    """Token de push de um aparelho. O token vai cifrado (keyring) e o hash serve de busca."""

    __tablename__ = "app_device"
    __table_args__ = (
        CheckConstraint(check_in("platform", values(DevicePlatform)), name="platform"),
        Index("uq_app_device_token", "tenant_id", "token_hash", unique=True),
    )

    id: Mapped[UuidPk]
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(10), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    token_cipher: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[CreatedAt]
    last_seen_at: Mapped[datetime | None]
