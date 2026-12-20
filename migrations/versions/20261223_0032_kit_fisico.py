"""Kit Físico em lote (P-05 evoluído, D131): plano, pedido do kit e pareamento de adesivos

- `tenant.plano_tier` (`basico` | `carro_chefe` | `escala`, CHECK): plano contratado, que define
  a cota do Kit Físico. **Sem** GRANT de UPDATE para `rentaldesk_app`: só a operação grava, pelo
  CLI `ativar-plano` com o papel de operações.
- `kit_fisico_orders`: pedido do kit (lote do plano ou avulso +10/+20), FORCE RLS. Cota congelada,
  contador `quantidade_selecionada` sempre dentro da cota (CHECK), um só `rascunho` por
  imobiliária (índice único parcial), confirmado só com a sede preenchida.
- `kit_adesivos`: código numerado de cada adesivo → REF do imóvel (vazio até parear), FORCE RLS,
  único por imobiliária.
- `kit_expedicoes_correios.kit_order_id` ganha a chave estrangeira para o pedido.
- Downgrade limpo para a 0031.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-23 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PEDIDO = "kit_fisico_orders"
ADESIVO = "kit_adesivos"
EXPEDICAO = "kit_expedicoes_correios"
TIERS = "('basico', 'carro_chefe', 'escala')"
STATUS = "status IN ('rascunho', 'confirmado', 'na_grafica', 'enviado', 'entregue', 'cancelado')"


def _rls(table: str) -> str:
    return f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {table}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


def _uuid(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, postgresql.UUID(as_uuid=True), nullable=nullable)


def _tempos() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]  # fmt: skip


def _pedido() -> None:
    op.create_table(
        PEDIDO,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        _uuid("tenant_id"),
        sa.Column("origem", sa.String(length=10), server_default="plano", nullable=False),
        sa.Column("plano_tier", sa.String(length=12), nullable=True),
        sa.Column("cota_total", sa.Integer(), nullable=False),
        sa.Column("quantidade_selecionada", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="rascunho", nullable=False),
        sa.Column("prefixo", sa.String(length=6), nullable=False),
        sa.Column("destino_sede_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("refs_json", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        _uuid("confirmed_by", nullable=True),
        *_tempos(),
        sa.CheckConstraint(STATUS, name=op.f("ck_kit_fisico_orders_status")),
        sa.CheckConstraint("origem IN ('plano', 'avulso')", name=op.f("ck_kit_fisico_orders_origem")),
        sa.CheckConstraint(f"plano_tier IS NULL OR plano_tier IN {TIERS}", name=op.f("ck_kit_fisico_orders_plano_tier")),
        sa.CheckConstraint("cota_total > 0", name=op.f("ck_kit_fisico_orders_cota_positiva")),
        sa.CheckConstraint("quantidade_selecionada >= 0 AND quantidade_selecionada <= cota_total", name=op.f("ck_kit_fisico_orders_dentro_da_cota")),
        sa.CheckConstraint("status IN ('rascunho', 'cancelado', 'entregue') OR (confirmed_at IS NOT NULL AND destino_sede_json IS NOT NULL)", name=op.f("ck_kit_fisico_orders_confirmado_com_sede")),
        sa.CheckConstraint("prefixo ~ '^[A-Z0-9]{6}$'", name=op.f("ck_kit_fisico_orders_prefixo_formato")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_kit_fisico_orders_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["confirmed_by"], ["app_user.id"], name=op.f("fk_kit_fisico_orders_confirmed_by_app_user"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kit_fisico_orders")),
    )  # fmt: skip
    op.create_index(op.f("ix_kit_fisico_orders_tenant_id"), PEDIDO, ["tenant_id"])
    op.create_index(
        "uq_kit_fisico_orders_rascunho", PEDIDO, ["tenant_id"], unique=True,
        postgresql_where=sa.text("status = 'rascunho'"),
    )  # fmt: skip
    op.create_index("uq_kit_fisico_orders_prefixo", PEDIDO, ["tenant_id", "prefixo"], unique=True)
    op.execute(_rls(PEDIDO))


def _adesivo() -> None:
    op.create_table(
        ADESIVO,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        _uuid("tenant_id"),
        _uuid("kit_order_id"),
        sa.Column("codigo", sa.String(length=10), nullable=False),
        sa.Column("property_ref", sa.String(length=20), nullable=True),
        sa.Column("pareado_em", sa.DateTime(timezone=True), nullable=True),
        _uuid("pareado_por", nullable=True),
        *_tempos(),
        sa.CheckConstraint("codigo ~ '^[A-Z0-9]{6}-[0-9]{3}$'", name=op.f("ck_kit_adesivos_codigo_formato")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_kit_adesivos_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["kit_order_id"], [f"{PEDIDO}.id"], name=op.f("fk_kit_adesivos_kit_order_id_kit_fisico_orders"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pareado_por"], ["app_user.id"], name=op.f("fk_kit_adesivos_pareado_por_app_user"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kit_adesivos")),
    )  # fmt: skip
    op.create_index(op.f("ix_kit_adesivos_tenant_id"), ADESIVO, ["tenant_id"])
    op.create_index(op.f("ix_kit_adesivos_kit_order_id"), ADESIVO, ["kit_order_id"])
    op.create_index("uq_kit_adesivos_codigo", ADESIVO, ["tenant_id", "codigo"], unique=True)
    op.execute(_rls(ADESIVO))


def upgrade() -> None:
    op.add_column("tenant", sa.Column("plano_tier", sa.String(length=12), nullable=True))
    op.create_check_constraint(
        op.f("ck_tenant_plano_tier"), "tenant", f"plano_tier IS NULL OR plano_tier IN {TIERS}"
    )
    _pedido()
    _adesivo()
    op.create_foreign_key(
        op.f("fk_kit_expedicoes_correios_kit_order_id_kit_fisico_orders"), EXPEDICAO, PEDIDO,
        ["kit_order_id"], ["id"], ondelete="SET NULL",
    )  # fmt: skip


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_kit_expedicoes_correios_kit_order_id_kit_fisico_orders"), EXPEDICAO,
        type_="foreignkey",
    )  # fmt: skip
    op.drop_table(ADESIVO)
    op.drop_table(PEDIDO)
    op.drop_constraint(op.f("ck_tenant_plano_tier"), "tenant", type_="check")
    op.drop_column("tenant", "plano_tier")
