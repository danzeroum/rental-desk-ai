"""Divulgação do imóvel (D129): contadores anônimos da Tela-Ponte `/i/{slug}/{ref}`.

Uma linha por imobiliária, dia (America/Sao_Paulo), imóvel, origem, tipo de visitante e evento,
com um inteiro. Nada de IP, User-Agent, cookie ou pessoa: só categorias fechadas.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import CheckConstraint, Date, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.sharing import EventType, Source, VisitorBucket
from app.models.base import Base, TenantScoped, UuidPk, check_in
from app.models.catalog import PROPERTY_CODE_CHECK
from app.models.enums import values


class ShareCounter(TenantScoped, Base):
    __tablename__ = "share_counter"
    __table_args__ = (
        CheckConstraint(check_in("source", values(Source)), name="source"),
        CheckConstraint(check_in("visitor_bucket", values(VisitorBucket)), name="visitor_bucket"),
        CheckConstraint(check_in("event_type", values(EventType)), name="event_type"),
        CheckConstraint(PROPERTY_CODE_CHECK.replace("code", "property_ref"), name="property_ref"),
        CheckConstraint("count >= 0", name="count_non_negative"),
        UniqueConstraint(
            "tenant_id", "day", "property_ref", "source", "visitor_bucket", "event_type",
            name="uq_share_counter_key",
        ),
    )  # fmt: skip

    id: Mapped[UuidPk]
    day: Mapped[date] = mapped_column(Date)
    property_ref: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(10))
    visitor_bucket: Mapped[str] = mapped_column(String(20))
    event_type: Mapped[str] = mapped_column(String(20))
    count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
