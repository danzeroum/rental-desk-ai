"""Ficha Web com fotos (D137, PR-C1)

- `property_photos`: até 8 fotos por imóvel (posição 1 = capa), ligadas ao código do imóvel,
  com os hashes das variantes (`webp`, `jpg`, `og`). FORCE RLS por `tenant_id`. Unicidade da
  posição adiada até o fim da transação (troca de ordem num UPDATE só).
- `tenant.ficha_web` (`off` | `galeria` | `galeria_chat`, padrão `off`): **sem** GRANT de
  UPDATE para a aplicação; só a operação grava (`definir-ficha-web`, papel de operações).
- Downgrade limpo para a 0034.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-26 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FOTOS = "property_photos"
MODOS = "ficha_web IN ('off', 'galeria', 'galeria_chat')"


def _hash(col: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{col} ~ '^[0-9a-f]{{16}}$'", name=op.f(f"ck_{FOTOS}_{col}"))


def upgrade() -> None:
    op.add_column("tenant", sa.Column("ficha_web", sa.String(length=14), server_default="off", nullable=False))  # fmt: skip
    op.create_check_constraint(op.f("ck_tenant_ficha_web"), "tenant", MODOS)
    op.create_table(
        FOTOS,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("property_code", sa.String(length=20), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("caption", sa.String(length=80), nullable=True),
        sa.Column("webp_hash", sa.String(length=16), nullable=False),
        sa.Column("jpg_hash", sa.String(length=16), nullable=False),
        sa.Column("og_hash", sa.String(length=16), nullable=False),
        sa.Column("width", sa.SmallInteger(), nullable=False),
        sa.Column("height", sa.SmallInteger(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("property_code ~ '^[A-Z0-9][A-Z0-9_-]{0,19}$'", name=op.f(f"ck_{FOTOS}_code")),
        sa.CheckConstraint("position BETWEEN 1 AND 8", name=op.f(f"ck_{FOTOS}_posicao")),
        sa.CheckConstraint("width > 0 AND height > 0", name=op.f(f"ck_{FOTOS}_dimensoes")),
        _hash("webp_hash"), _hash("jpg_hash"), _hash("og_hash"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f(f"fk_{FOTOS}_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f(f"fk_{FOTOS}_created_by_app_user"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{FOTOS}")),
        sa.UniqueConstraint("tenant_id", "property_code", "position", name="uq_property_photos_posicao", deferrable=True, initially="DEFERRED"),
    )  # fmt: skip
    op.create_index(op.f(f"ix_{FOTOS}_tenant_id"), FOTOS, ["tenant_id"])
    op.create_index("ix_property_photos_imovel", FOTOS, ["tenant_id", "property_code"])
    op.execute(f"""
ALTER TABLE {FOTOS} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {FOTOS} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {FOTOS}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
""")


def downgrade() -> None:
    op.drop_table(FOTOS)
    op.drop_constraint(op.f("ck_tenant_ficha_web"), "tenant", type_="check")
    op.drop_column("tenant", "ficha_web")
