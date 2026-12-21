"""Fotos da Ficha Web (D137, PR-C1).

`property_photos` liga cada foto ao **código** do imóvel (não ao snapshot): a foto sobrevive a
uma nova aprovação do catálogo, mas só é servida enquanto o imóvel estiver no catálogo ativo
aprovado. FORCE RLS por `tenant_id`. Até 8 por imóvel; a posição 1 é a capa. A unicidade da
posição é adiada até o fim da transação, para a troca de ordem acontecer num UPDATE só.

Os arquivos ficam no disco (`FichaFotoStorage`, chave `<tenant>/<hash>.<ext>`) e são
endereçados pelo conteúdo: `webp_hash`, `jpg_hash` e `og_hash` (16 hex do SHA-256).
"""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, SmallInteger, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.ficha_midia import MAX_FOTOS, MAX_LEGENDA
from app.models.base import Base, CreatedAt, TenantScoped, UuidPk
from app.models.catalog import PROPERTY_CODE_CHECK

HASH_CHECK = "{col} ~ '^[0-9a-f]{{16}}$'"


class PropertyPhoto(TenantScoped, Base):
    __tablename__ = "property_photos"
    __table_args__ = (
        CheckConstraint(PROPERTY_CODE_CHECK.replace("code", "property_code"), name="code"),
        CheckConstraint(f"position BETWEEN 1 AND {MAX_FOTOS}", name="posicao"),
        CheckConstraint(HASH_CHECK.format(col="webp_hash"), name="webp_hash"),
        CheckConstraint(HASH_CHECK.format(col="jpg_hash"), name="jpg_hash"),
        CheckConstraint(HASH_CHECK.format(col="og_hash"), name="og_hash"),
        CheckConstraint("width > 0 AND height > 0", name="dimensoes"),
        UniqueConstraint(
            "tenant_id",
            "property_code",
            "position",
            name="uq_property_photos_posicao",
            deferrable=True,
            initially="DEFERRED",
        ),
        Index("ix_property_photos_imovel", "tenant_id", "property_code"),
    )

    id: Mapped[UuidPk]
    property_code: Mapped[str] = mapped_column(String(20))
    position: Mapped[int] = mapped_column(SmallInteger)
    caption: Mapped[str | None] = mapped_column(String(MAX_LEGENDA))
    """Legenda opcional, conferida contra D101 e DMN-08 antes de gravar."""
    webp_hash: Mapped[str] = mapped_column(String(16))
    jpg_hash: Mapped[str] = mapped_column(String(16))
    og_hash: Mapped[str] = mapped_column(String(16))
    width: Mapped[int] = mapped_column(SmallInteger)
    height: Mapped[int] = mapped_column(SmallInteger)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_at: Mapped[CreatedAt]

    def hashes(self) -> tuple[str, str, str]:
        return self.webp_hash, self.jpg_hash, self.og_hash
