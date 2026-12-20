"""fila de propostas/lances: intenção não vinculante, sem IA negociar (D129)

- `proposal`: uma linha por lance, proposta, permuta, pedido de desconto ou condição especial
  detectados de forma determinística (DMN-02). Tipo, valor citado pelo cliente (centavos),
  condições, trecho literal já mascarado (≤ 280), flag de horário comercial, status
  `pendente`/`retornado` (com quem e quando), qualificação fixa `intencao_nao_vinculante` e a
  versão do template de resposta. FORCE RLS `tenant_isolation`, como as demais tabelas de negócio.
- O contato do cliente não é copiado: fica na conversa (RLS). A exclusão do titular apaga em
  cascata; a retenção D097 limpa o trecho junto com as mensagens.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-21 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = "kind IN ('valor', 'permuta', 'desconto', 'condicao')"
STATUSES = "status IN ('pendente', 'retornado')"
RLS = """
ALTER TABLE proposal ENABLE ROW LEVEL SECURITY;
ALTER TABLE proposal FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON proposal
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


def upgrade() -> None:
    op.create_table(
        "proposal",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("handoff_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("property_ref", sa.String(length=20), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=True),
        sa.Column("conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("in_business_hours", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pendente", nullable=False),
        sa.Column("qualification", sa.String(length=30), server_default="intencao_nao_vinculante", nullable=False),
        sa.Column("template_version", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("returned_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(KINDS, name=op.f("ck_proposal_kind")),
        sa.CheckConstraint(STATUSES, name=op.f("ck_proposal_status")),
        sa.CheckConstraint("qualification = 'intencao_nao_vinculante'", name=op.f("ck_proposal_qualification")),
        sa.CheckConstraint("amount_cents IS NULL OR amount_cents > 0", name=op.f("ck_proposal_amount_positive")),
        sa.CheckConstraint("(status = 'retornado') = (returned_at IS NOT NULL)", name=op.f("ck_proposal_returned_recorded")),
        sa.CheckConstraint("char_length(excerpt) <= 280", name=op.f("ck_proposal_excerpt_short")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_proposal_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversation.id"], name=op.f("fk_proposal_conversation_id_conversation"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["handoff_id"], ["handoff.id"], name=op.f("fk_proposal_handoff_id_handoff"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["returned_by"], ["app_user.id"], name=op.f("fk_proposal_returned_by_app_user"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposal")),
    )  # fmt: skip
    op.create_index(op.f("ix_proposal_tenant_id"), "proposal", ["tenant_id"])
    op.create_index(op.f("ix_proposal_conversation_id"), "proposal", ["conversation_id"])
    op.create_index("ix_proposal_queue", "proposal", ["tenant_id", "status", "created_at"])
    op.execute(RLS)


def downgrade() -> None:
    op.drop_table("proposal")
