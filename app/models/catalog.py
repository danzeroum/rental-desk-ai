"""Dados aprovados pela imobiliária: snapshots, imóveis, tarifas e bloqueios.

Imóveis e tarifas pertencem a um snapshot imutável; o tenant aponta para o
snapshot aprovado em uso (`tenant.active_snapshot_id`). Bloqueios não são
versionados: mudam a qualquer hora (painel, lembrete, iCal) e referenciam o
imóvel pelo código, que é estável entre snapshots.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.catalog import PropertyData, PropertyType
from app.domain.modality import Modality
from app.models.base import Base, CreatedAt, TenantScoped, UuidPk, check_in
from app.models.enums import BlockSource, SnapshotSource, SnapshotStatus, values
from app.models.tenant import MODALITIES_CHECK

PROPERTY_CODE_CHECK = "code ~ '^[A-Z0-9][A-Z0-9_-]{0,19}$'"


class DataSnapshot(TenantScoped, Base):
    __tablename__ = "data_snapshot"
    __table_args__ = (
        UniqueConstraint("tenant_id", "version"),
        CheckConstraint(check_in("status", values(SnapshotStatus)), name="status"),
        CheckConstraint(check_in("source", values(SnapshotSource)), name="source"),
        CheckConstraint(
            "(status IN ('approved', 'superseded')) = (approved_at IS NOT NULL)",
            name="approval_recorded",
        ),
        CheckConstraint("length(content_hash) = 64", name="content_hash_sha256"),
    )

    id: Mapped[UuidPk]
    version: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), server_default=SnapshotStatus.DRAFT.value)
    content_hash: Mapped[str] = mapped_column(String(64))
    """SHA-256 (hex) do conteúdo normalizado; vai para o audit_log de cada resposta."""
    file_name: Mapped[str | None] = mapped_column(String(255))
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    """Aba Regras: chave/valor curto (check-in, check-out, caução, pagamento, cancelamento)."""
    warnings: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'"))
    """Avisos não bloqueantes da importação (RF14), mostrados no painel."""
    blocks: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'"))
    """Aba Bloqueios do arquivo; viram linhas de `block` na aprovação (RF15)."""
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_at: Mapped[CreatedAt]
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None]


class Property(TenantScoped, Base):
    """Imóvel numa versão dos dados. Atributo `None` = desconhecido, nunca "não" (RF09)."""

    __tablename__ = "property"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "code"),
        CheckConstraint(PROPERTY_CODE_CHECK, name="code_format"),
        CheckConstraint("max_guests IS NULL OR max_guests > 0", name="max_guests_positive"),
        CheckConstraint(MODALITIES_CHECK, name="modalities"),
        CheckConstraint(
            "max_guests IS NOT NULL OR NOT ('temporada' = ANY(modalities))",
            name="season_has_capacity",
        ),
        CheckConstraint(
            "sale_price_cents IS NOT NULL OR NOT ('venda' = ANY(modalities))",
            name="sale_has_price",
        ),
        CheckConstraint(
            "monthly_rent_cents IS NOT NULL OR NOT ('locacao_anual' = ANY(modalities))",
            name="rent_has_price",
        ),
        CheckConstraint(
            "property_type IS NULL OR property_type IN "
            "('casa', 'apartamento', 'terreno', 'comercial')",
            name="property_type",
        ),
        CheckConstraint(
            "coalesce(sale_price_cents, 0) >= 0 AND coalesce(monthly_rent_cents, 0) >= 0 AND "
            "coalesce(condo_fee_cents, 0) >= 0 AND coalesce(iptu_cents, 0) >= 0",
            name="money_non_negative",
        ),
        # Fase N+2 · btv-sync: proveniência escopada por domínio (catálogo).
        CheckConstraint(
            "catalog_source_kind IS NULL OR catalog_source_kind IN "
            "('crm', 'erp', 'manual', 'registry', 'sensor', 'xml_feed', 'ical')",
            name="catalog_source_kind",
        ),
    )

    id: Mapped[UuidPk]
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_snapshot.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(120))
    neighborhood: Mapped[str | None] = mapped_column(String(120))
    photos_url: Mapped[str | None] = mapped_column(Text)
    max_guests: Mapped[int | None] = mapped_column(Integer)
    bedrooms: Mapped[int | None] = mapped_column(Integer)
    suites: Mapped[int | None] = mapped_column(Integer)
    bathrooms: Mapped[int | None] = mapped_column(Integer)
    parking_spots: Mapped[int | None] = mapped_column(Integer)
    has_pool: Mapped[bool | None] = mapped_column(Boolean)
    accepts_pets: Mapped[bool | None] = mapped_column(Boolean)
    allows_parties: Mapped[bool | None] = mapped_column(Boolean)
    ac_in_bedrooms: Mapped[bool | None] = mapped_column(Boolean)
    has_wifi: Mapped[bool | None] = mapped_column(Boolean)
    has_barbecue: Mapped[bool | None] = mapped_column(Boolean)
    beach_distance_m: Mapped[int | None] = mapped_column(Integer)
    public_notes: Mapped[str | None] = mapped_column(Text)
    modalities: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), server_default=text("'{temporada}'")
    )
    """Modalidades em que o imóvel é oferecido (D052). Padrão: só temporada."""
    property_type: Mapped[str | None] = mapped_column(String(20))
    sale_price_cents: Mapped[int | None] = mapped_column(BigInteger)
    monthly_rent_cents: Mapped[int | None] = mapped_column(BigInteger)
    condo_fee_cents: Mapped[int | None] = mapped_column(BigInteger)
    """Condomínio por mês."""
    iptu_cents: Mapped[int | None] = mapped_column(BigInteger)
    """IPTU por mês."""
    furnished: Mapped[bool | None] = mapped_column(Boolean)
    address: Mapped[str | None] = mapped_column(String(200))
    """D101: endereço (rua e número) da planilha, opcional. Só a equipe vê e o mapa da visita
    usa; ficha e respostas ao cliente seguem só com o bairro."""
    postal_code: Mapped[str | None] = mapped_column(String(9))
    """D101: CEP opcional (`00000-000`), só para a equipe e o mapa da visita."""

    # --- Fase N+2 · contrato btv.sync.item-state.v1 escopado por domínio --------
    catalog_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """UTC do último item confirmado no catálogo; renova também em ciclo `not_modified`.
    Não confundir com iCal/tarifas, que terão seus próprios domínios e colunas."""
    catalog_source_kind: Mapped[str | None] = mapped_column(String(20))
    """Proveniência do dado (vocabulário btv-sync); `manual` fica exempt quando permitido."""
    catalog_content_hash: Mapped[str | None] = mapped_column(String(64))
    """sha256 canônico do payload do imóvel (sem float, NFC, distinção 0/None/"" — S5)."""

    def to_data(self) -> PropertyData:
        """Linha do banco → dado puro do domínio (busca, cartões, hash do catálogo)."""
        return PropertyData(
            code=self.code, title=self.title, neighborhood=self.neighborhood,
            photos_url=self.photos_url, max_guests=self.max_guests, bedrooms=self.bedrooms,
            suites=self.suites, bathrooms=self.bathrooms, parking_spots=self.parking_spots,
            has_pool=self.has_pool, accepts_pets=self.accepts_pets,
            allows_parties=self.allows_parties, ac_in_bedrooms=self.ac_in_bedrooms,
            has_wifi=self.has_wifi, has_barbecue=self.has_barbecue,
            beach_distance_m=self.beach_distance_m, public_notes=self.public_notes,
            modalities=tuple(Modality(m) for m in self.modalities or ["temporada"]),
            property_type=PropertyType(self.property_type) if self.property_type else None,
            sale_price_cents=self.sale_price_cents, monthly_rent_cents=self.monthly_rent_cents,
            condo_fee_cents=self.condo_fee_cents, iptu_cents=self.iptu_cents,
            furnished=self.furnished, address=self.address, postal_code=self.postal_code,
        )  # fmt: skip


class Rate(TenantScoped, Base):
    """Tarifa de um período. Dinheiro em centavos (SPEC, seção 6)."""

    __tablename__ = "rate"
    __table_args__ = (
        CheckConstraint("end_date > start_date", name="period_valid"),
        CheckConstraint("daily_cents >= 0", name="daily_non_negative"),
        CheckConstraint("min_nights >= 1", name="min_nights_positive"),
        CheckConstraint("cleaning_fee_cents >= 0", name="cleaning_non_negative"),
        CheckConstraint(
            "(package_cents IS NULL) = (package_name IS NULL)", name="package_complete"
        ),
        CheckConstraint("package_cents IS NULL OR package_cents >= 0", name="package_non_negative"),
        Index("ix_rate_lookup", "snapshot_id", "property_code", "start_date"),
    )

    id: Mapped[UuidPk]
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_snapshot.id", ondelete="CASCADE")
    )
    property_code: Mapped[str] = mapped_column(String(20))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    daily_cents: Mapped[int] = mapped_column(BigInteger)
    min_nights: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    package_name: Mapped[str | None] = mapped_column(String(60))
    package_cents: Mapped[int | None] = mapped_column(BigInteger)
    package_closed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    cleaning_fee_cents: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))


class Block(TenantScoped, Base):
    """Período ocupado. Mesma convenção da estadia: `start_date` ≤ noite < `end_date`."""

    __tablename__ = "block"
    __table_args__ = (
        CheckConstraint("end_date > start_date", name="period_valid"),
        CheckConstraint(check_in("source", values(BlockSource)), name="source"),
        Index("ix_block_lookup", "tenant_id", "property_code", "start_date"),
        Index(
            "uq_block_external",
            "tenant_id",
            "source",
            "external_uid",
            unique=True,
            postgresql_where=text("external_uid IS NOT NULL"),
        ),
    )

    id: Mapped[UuidPk]
    property_code: Mapped[str] = mapped_column(String(20))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(20))
    external_uid: Mapped[str | None] = mapped_column(String(255))
    """iCal: `<id do link>:<UID do evento>`, para sincronizar sem duplicar (RF26)."""
    calendar_feed_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calendar_feed.id", ondelete="CASCADE"), index=True
    )
    """iCal: link de origem; remover o link remove os bloqueios dele."""
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(String(200))
    """Observação do bloqueio manual feito no app (D098)."""
    created_at: Mapped[CreatedAt]


class SyncState:
    """Situação de uma sincronização periódica (iCal, planilha Google)."""

    last_attempt_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(String(300))
    """Mensagem para o painel (sem dado pessoal)."""
    alerted_at: Mapped[datetime | None]
    """Alerta das 3 falhas seguidas já dado (zera no próximo sucesso)."""


class CalendarFeed(SyncState, TenantScoped, Base):
    """Link iCal de uma casa (RF26). O endereço costuma ter um token secreto: fica cifrado."""

    __tablename__ = "calendar_feed"
    __table_args__ = (
        CheckConstraint(PROPERTY_CODE_CHECK.replace("code", "property_code"), name="code"),
    )

    id: Mapped[UuidPk]
    property_code: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(40))
    """Origem para o gestor (Airbnb, Booking, Vrbo, outro), deduzida do endereço."""
    url_enc: Mapped[bytes] = mapped_column(LargeBinary)
    url_hint: Mapped[str] = mapped_column(String(80))
    """Domínio e final do endereço, para o gestor reconhecer o link sem expor o token."""
    events: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_at: Mapped[CreatedAt]


class SheetLink(SyncState, TenantScoped, Base):
    """Planilha Google sincronizada (RF27): uma por imobiliária."""

    __tablename__ = "sheet_link"
    __table_args__ = (UniqueConstraint("tenant_id"),)

    id: Mapped[UuidPk]
    sheet_id: Mapped[str] = mapped_column(String(100))
    last_content_hash: Mapped[str | None] = mapped_column(String(64))
    """Hash da última leitura, para não refazer nada quando a planilha não mudou."""
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_at: Mapped[CreatedAt]
