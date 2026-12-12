"""imagens no chat e endereço opcional do imóvel (D101)

- `conversation_media`: imagem enviada pela equipe numa conversa (o arquivo fica no
  `MediaStorage`, fora do banco; aqui só a chave, o tipo, o tamanho, o hash e o prazo).
  RLS ENABLE + FORCE e a política `tenant_isolation` de sempre. `purged_at` marca o expurgo
  pela política de retenção (o registro fica; o arquivo sai).
- `property.address` e `property.postal_code`: endereço e CEP opcionais da planilha. Só a
  equipe vê; ficha e respostas ao cliente continuam com bairro e cidade.
- Downgrade limpo para a 0024: a tabela e as colunas novas saem (os arquivos em disco não são
  apagados pela migração; ver runbook).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-12 18:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "conversation_media"

RLS = f"""
ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {TABLE}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"),
                  nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("message_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("storage_key", sa.String(length=200), nullable=False),
        sa.Column("mime_type", sa.String(length=20), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.CheckConstraint("mime_type IN ('image/jpeg', 'image/png', 'image/webp')",
                           name=op.f("ck_conversation_media_mime_type")),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_conversation_media_size_positive")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"],
                                name=op.f("fk_conversation_media_tenant_id_tenant"),
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversation.id"],
                                name=op.f("fk_conversation_media_conversation_id_conversation"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["message_id"], ["message.id"],
                                name=op.f("fk_conversation_media_message_id_message"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_media")),
    )  # fmt: skip
    op.create_index(op.f("ix_conversation_media_tenant_id"), TABLE, ["tenant_id"])
    op.create_index("uq_conversation_media_message", TABLE, ["message_id"], unique=True)
    op.create_index(
        "ix_conversation_media_due", TABLE, ["tenant_id", "expires_at"],
        postgresql_where=sa.text("purged_at IS NULL"),
    )  # fmt: skip
    op.execute(RLS)

    op.add_column("property", sa.Column("address", sa.String(length=200), nullable=True))
    op.add_column("property", sa.Column("postal_code", sa.String(length=9), nullable=True))


def downgrade() -> None:
    op.drop_column("property", "postal_code")
    op.drop_column("property", "address")
    # Política e RLS saem junto com a tabela (DROP TABLE); nada fica para trás.
    op.drop_table(TABLE)
