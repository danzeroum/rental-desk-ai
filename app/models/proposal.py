"""Fila de propostas/lances (D129, P-02 subfluxo de lance, DMN-02).

Intenção **não vinculante** registrada sem IA decidir nada: tipo, valor citado pelo cliente,
condições, trecho literal já mascarado (CPF, cartão, e-mail, Pix) e a flag de horário. O contato
fica na conversa (RLS); o livro de decisões só recebe o evento anônimo. Retenção D097: o trecho é
limpo junto com as mensagens da conversa; a exclusão do titular apaga em cascata.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.proposal import QUALIFICATION, OfferKind, ProposalStatus
from app.models.base import Base, CreatedAt, TenantScoped, UuidPk, check_in
from app.models.enums import values


class Proposal(TenantScoped, Base):
    __tablename__ = "proposal"
    __table_args__ = (
        CheckConstraint(check_in("kind", values(OfferKind)), name="kind"),
        CheckConstraint(check_in("status", values(ProposalStatus)), name="status"),
        CheckConstraint(f"qualification = '{QUALIFICATION}'", name="qualification"),
        CheckConstraint("amount_cents IS NULL OR amount_cents > 0", name="amount_positive"),
        CheckConstraint(
            "(status = 'retornado') = (returned_at IS NOT NULL)", name="returned_recorded"
        ),
        CheckConstraint("char_length(excerpt) <= 280", name="excerpt_short"),
        Index("ix_proposal_queue", "tenant_id", "status", "created_at"),
    )

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE"), index=True
    )
    handoff_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("handoff.id", ondelete="SET NULL")
    )
    property_ref: Mapped[str | None] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(20))
    amount_cents: Mapped[int | None] = mapped_column(BigInteger)
    conditions: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    excerpt: Mapped[str] = mapped_column(Text)
    in_business_hours: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20), server_default=ProposalStatus.PENDENTE.value)
    qualification: Mapped[str] = mapped_column(String(30), server_default=QUALIFICATION)
    template_version: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[CreatedAt]
    returned_at: Mapped[datetime | None]
    returned_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
