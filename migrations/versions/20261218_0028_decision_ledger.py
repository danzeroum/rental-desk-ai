"""livro de decisões por turno (D123)

- `decision_ledger`: uma linha por turno respondido, gravada **depois** do commit do turno
  (fail-open, atrás de `DECISION_LEDGER_ENABLED`). Só categorias, números, códigos de imóvel
  do catálogo e hash do catálogo; nada de pessoa, texto, endereço/CEP (D101) ou URL.
- FORCE RLS por `tenant_id` (política `tenant_isolation`, como as demais tabelas de negócio).
- A aplicação só insere e lê: UPDATE, DELETE e TRUNCATE revogados de `rentaldesk_app`. O
  expurgo por idade (`DECISION_LEDGER_RETENTION_DAYS`) roda no scheduler com `rentaldesk_ops`.
- Índices `(tenant_id, created_at DESC)` (Cockpit) e `(created_at)` (expurgo em lotes).

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-18 18:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OUTCOMES = "validator_outcome IN ('approved', 'rejected', 'fallback', 'skipped')"
RLS = """
ALTER TABLE decision_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE decision_ledger FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON decision_ledger
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
REVOKE UPDATE, DELETE, TRUNCATE ON decision_ledger FROM rentaldesk_app;
"""


def upgrade() -> None:
    op.create_table(
        "decision_ledger",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("correlation_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("is_test_drive", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("snapshot_version", sa.Integer(), nullable=True),
        sa.Column("catalog_hash", sa.String(length=64), nullable=True),
        sa.Column("intent", sa.String(length=48), nullable=True),
        sa.Column("rule_applied", sa.String(length=48), nullable=True),
        sa.Column("validator_outcome", sa.String(length=16), nullable=False),
        sa.Column("handoff_reason", sa.String(length=48), nullable=True),
        sa.Column("llm_model", sa.String(length=80), nullable=True),
        sa.Column("prompt_version", sa.String(length=32), nullable=True),
        sa.Column("tokens_in", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("tokens_out", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("property_codes", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("elevated_event", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("elevated_details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint(OUTCOMES, name=op.f("ck_decision_ledger_validator_outcome")),
        sa.CheckConstraint("elevated_event OR elevated_details IS NULL", name=op.f("ck_decision_ledger_details_only_when_elevated")),
        sa.CheckConstraint("tokens_in >= 0 AND tokens_out >= 0 AND (latency_ms IS NULL OR latency_ms >= 0)", name=op.f("ck_decision_ledger_non_negative")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_decision_ledger_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decision_ledger")),
    )  # fmt: skip
    op.create_index(op.f("ix_decision_ledger_tenant_id"), "decision_ledger", ["tenant_id"])
    op.create_index(
        "ix_decision_ledger_tenant_id_created_at",
        "decision_ledger",
        ["tenant_id", sa.text("created_at DESC")],
    )
    op.create_index("ix_decision_ledger_created_at", "decision_ledger", ["created_at"])
    op.execute(RLS)


def downgrade() -> None:
    # Política, RLS, índices e permissões saem com a tabela.
    op.drop_table("decision_ledger")
