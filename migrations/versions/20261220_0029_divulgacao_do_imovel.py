"""divulgação do imóvel: slug imutável e contadores anônimos da Tela-Ponte (D128)

- `tenant.slug` passa a ser imutável no banco (gatilho `tenant_slug_immutable`): o link curto
  `/i/{slug}/{ref}` vai impresso em placa de rua e não pode quebrar por renomeação. O papel da
  aplicação já não tinha UPDATE na coluna; o gatilho vale também para operações e dono.
- `share_counter`: contagem diária e anônima da Tela-Ponte por imóvel, origem (`?src=`), tipo de
  visitante e evento. Sem IP, sem User-Agent, sem cookie, sem pessoa: só categorias fechadas
  (CHECK) e um inteiro. FORCE RLS `tenant_isolation`, como as demais tabelas de negócio.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-20 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = "source IN ('placa', 'social', 'pdf', 'bio', 'portal', 'direto')"
BUCKETS = "visitor_bucket IN ('visitante_humano', 'preview_social', 'outro')"
EVENTS = (
    "event_type IN ('view', 'preview_social', 'click_whatsapp', 'click_site', 'fallback_view')"
)
CODE = "property_ref ~ '^[A-Z0-9][A-Z0-9_-]{0,19}$'"

SLUG_IMMUTABLE = """
CREATE FUNCTION tenant_slug_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.slug IS DISTINCT FROM OLD.slug THEN
    RAISE EXCEPTION 'tenant.slug é imutável (link curto impresso em placa)'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER tenant_slug_immutable BEFORE UPDATE OF slug ON tenant
  FOR EACH ROW EXECUTE FUNCTION tenant_slug_immutable();
"""
RLS = """
ALTER TABLE share_counter ENABLE ROW LEVEL SECURITY;
ALTER TABLE share_counter FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON share_counter
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


def upgrade() -> None:
    op.execute(SLUG_IMMUTABLE)
    op.create_table(
        "share_counter",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("property_ref", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("visitor_bucket", sa.String(length=20), nullable=False),
        sa.Column("event_type", sa.String(length=20), nullable=False),
        sa.Column("count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint(SOURCES, name=op.f("ck_share_counter_source")),
        sa.CheckConstraint(BUCKETS, name=op.f("ck_share_counter_visitor_bucket")),
        sa.CheckConstraint(EVENTS, name=op.f("ck_share_counter_event_type")),
        sa.CheckConstraint(CODE, name=op.f("ck_share_counter_property_ref")),
        sa.CheckConstraint("count >= 0", name=op.f("ck_share_counter_count_non_negative")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_share_counter_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_share_counter")),
        sa.UniqueConstraint(
            "tenant_id", "day", "property_ref", "source", "visitor_bucket", "event_type",
            name="uq_share_counter_key",
        ),
    )  # fmt: skip
    op.create_index(op.f("ix_share_counter_tenant_id"), "share_counter", ["tenant_id"])
    op.execute(RLS)


def downgrade() -> None:
    op.drop_table("share_counter")
    op.execute("DROP TRIGGER IF EXISTS tenant_slug_immutable ON tenant")
    op.execute("DROP FUNCTION IF EXISTS tenant_slug_immutable()")
