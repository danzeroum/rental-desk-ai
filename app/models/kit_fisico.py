"""Pedido do Kit Físico e pareamento de adesivos (D131), no tenant da imobiliária dona do kit.

`kit_fisico_orders`: um pedido por lote (o do plano ou um avulso de +10/+20), FORCE RLS. A cota
é congelada na criação; a seleção (`refs_json`) e o contador mudam só por `UPDATE` condicional
(débito atômico) e só em `rascunho`. Um só rascunho por imobiliária. O endereço da sede
(`destino_sede_json`) fica aqui, sob RLS, e sai na retenção D097 com o pedido entregue.

`kit_adesivos`: código numerado de cada adesivo → REF do imóvel (vazio no lote avulso até a
imobiliária parear). A página pública `/a/{slug}/{código}` lê este par; sem par, DMN-04.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantScoped, Timestamped, UuidPk, check_in

STATUS_KIT = ("rascunho", "confirmado", "na_grafica", "enviado", "entregue", "cancelado")
ORIGENS_KIT = ("plano", "avulso")
TIERS_KIT = ("basico", "carro_chefe", "escala")


class KitFisicoOrder(TenantScoped, Timestamped, Base):
    __tablename__ = "kit_fisico_orders"
    __table_args__ = (
        CheckConstraint(check_in("status", STATUS_KIT), name="status"),
        CheckConstraint(check_in("origem", ORIGENS_KIT), name="origem"),
        CheckConstraint(
            "plano_tier IS NULL OR " + check_in("plano_tier", TIERS_KIT), name="plano_tier"
        ),
        CheckConstraint("cota_total > 0", name="cota_positiva"),
        CheckConstraint(
            "quantidade_selecionada >= 0 AND quantidade_selecionada <= cota_total",
            name="dentro_da_cota",
        ),
        CheckConstraint(
            "status IN ('rascunho', 'cancelado', 'entregue') OR "
            "(confirmed_at IS NOT NULL AND destino_sede_json IS NOT NULL)",
            name="confirmado_com_sede",
        ),
        CheckConstraint("prefixo ~ '^[A-Z0-9]{6}$'", name="prefixo_formato"),
        Index(
            "uq_kit_fisico_orders_rascunho",
            "tenant_id",
            unique=True,
            postgresql_where=text("status = 'rascunho'"),
        ),
        Index("uq_kit_fisico_orders_prefixo", "tenant_id", "prefixo", unique=True),
    )

    id: Mapped[UuidPk]
    origem: Mapped[str] = mapped_column(String(10), server_default="plano")
    plano_tier: Mapped[str | None] = mapped_column(String(12))
    cota_total: Mapped[int] = mapped_column(Integer)
    quantidade_selecionada: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(12), server_default="rascunho")
    prefixo: Mapped[str] = mapped_column(String(6))
    """Prefixo dos códigos dos adesivos deste lote (`PREFIXO-001`)."""
    destino_sede_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    refs_json: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    confirmed_at: Mapped[datetime | None]
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )


class KitAdesivo(TenantScoped, Timestamped, Base):
    __tablename__ = "kit_adesivos"
    __table_args__ = (
        CheckConstraint("codigo ~ '^[A-Z0-9]{6}-[0-9]{3}$'", name="codigo_formato"),
        Index("uq_kit_adesivos_codigo", "tenant_id", "codigo", unique=True),
    )

    id: Mapped[UuidPk]
    kit_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kit_fisico_orders.id", ondelete="CASCADE"), index=True
    )
    codigo: Mapped[str] = mapped_column(String(10))
    property_ref: Mapped[str | None] = mapped_column(String(20))
    pareado_em: Mapped[datetime | None]
    pareado_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
