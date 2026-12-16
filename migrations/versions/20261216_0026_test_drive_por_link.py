"""test-drive por link para imobiliária real (D106)

- `demo_link` deixa de ser global: ganha `tenant_id`, `mode`, `expires_at`, `max_messages`,
  `messages_used` e `purged_at`, com FORCE RLS:
  - leitura: a própria imobiliária, um operador ativo ou quem traz o hash do token
    (`app.demo_token_hash`, uma transação por vez);
  - criação e alteração: o operador ou a sessão da imobiliária do link;
  - DELETE continua revogado da aplicação (desde a 0009): nenhum link é apagado.
- **Links do kit antigo (D045), migração segura:** antes de qualquer NOT NULL, cada link
  existente ganha os padrões novos (modo cliente, limite de 200) e vence na hora, já marcado
  como expurgado. Nada é apagado. Eles ficam sem imobiliária (o kit só abria imobiliárias
  fictícias), por isso `tenant_id` é obrigatório só para link não expurgado (CHECK
  `tenant_or_legacy`).
- `demo_visitor`: o telefone fictício de cada visitante, isolado por imobiliária (FORCE RLS).

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-16 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LINK_RLS = """
CREATE FUNCTION app_demo_token_hash() RETURNS text
LANGUAGE sql STABLE AS $$ SELECT NULLIF(current_setting('app.demo_token_hash', true), '') $$;
ALTER TABLE demo_link ENABLE ROW LEVEL SECURITY;
ALTER TABLE demo_link FORCE ROW LEVEL SECURITY;
CREATE POLICY demo_link_read ON demo_link FOR SELECT
  USING (tenant_id = app_current_tenant() OR app_current_user_is_operator()
         OR token_hash = app_demo_token_hash());
CREATE POLICY demo_link_insert ON demo_link FOR INSERT
  WITH CHECK (tenant_id IS NOT NULL
              AND (tenant_id = app_current_tenant() OR app_current_user_is_operator()));
CREATE POLICY demo_link_update ON demo_link FOR UPDATE
  USING (tenant_id = app_current_tenant() OR app_current_user_is_operator())
  WITH CHECK (tenant_id IS NOT NULL
              AND (tenant_id = app_current_tenant() OR app_current_user_is_operator()));
REVOKE DELETE, TRUNCATE ON demo_link FROM rentaldesk_app;
"""
VISITOR_RLS = """
ALTER TABLE demo_visitor ENABLE ROW LEVEL SECURITY;
ALTER TABLE demo_visitor FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON demo_visitor
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


def upgrade() -> None:
    op.add_column("demo_link", sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("demo_link", sa.Column("mode", sa.String(length=16), nullable=True))
    op.add_column("demo_link", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("demo_link", sa.Column("max_messages", sa.Integer(), nullable=True))
    op.add_column(
        "demo_link",
        sa.Column("messages_used", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("demo_link", sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True))
    # Links do kit antigo: padrões novos, vencidos agora e já expurgados (nada é apagado).
    op.execute(
        "UPDATE demo_link SET mode = 'cliente', max_messages = 200, expires_at = now(), "
        "purged_at = now() WHERE tenant_id IS NULL"
    )
    for column in ("mode", "expires_at", "max_messages"):
        op.alter_column("demo_link", column, nullable=False)
    op.create_foreign_key(
        op.f("fk_demo_link_tenant_id_tenant"), "demo_link", "tenant", ["tenant_id"], ["id"],
        ondelete="RESTRICT",
    )  # fmt: skip
    op.create_index(op.f("ix_demo_link_tenant_id"), "demo_link", ["tenant_id"])
    for name, condition in (
        ("mode", "mode IN ('cliente', 'apresentacao')"),
        ("max_messages_range", "max_messages BETWEEN 1 AND 2000"),
        ("messages_used_range", "messages_used BETWEEN 0 AND max_messages"),
        ("tenant_or_legacy", "tenant_id IS NOT NULL OR purged_at IS NOT NULL"),
    ):
        op.create_check_constraint(op.f(f"ck_demo_link_{name}"), "demo_link", condition)
    op.create_table(
        "demo_visitor",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("link_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cookie_hash", sa.String(length=64), nullable=False),
        sa.Column("phone_e164", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["link_id"], ["demo_link.id"], name=op.f("fk_demo_visitor_link_id_demo_link"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_demo_visitor_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demo_visitor")),
        sa.UniqueConstraint("tenant_id", "phone_e164", name=op.f("uq_demo_visitor_tenant_id_phone_e164")),
    )  # fmt: skip
    op.create_index("ix_demo_visitor_cookie_hash", "demo_visitor", ["cookie_hash"])
    op.create_index(op.f("ix_demo_visitor_link_id"), "demo_visitor", ["link_id"])
    op.create_index(op.f("ix_demo_visitor_tenant_id"), "demo_visitor", ["tenant_id"])
    op.execute(LINK_RLS)
    op.execute(VISITOR_RLS)


def downgrade() -> None:
    # Política e RLS do visitante saem com a tabela.
    op.drop_table("demo_visitor")
    op.execute(
        """
DROP POLICY IF EXISTS demo_link_read ON demo_link;
DROP POLICY IF EXISTS demo_link_insert ON demo_link;
DROP POLICY IF EXISTS demo_link_update ON demo_link;
ALTER TABLE demo_link NO FORCE ROW LEVEL SECURITY;
ALTER TABLE demo_link DISABLE ROW LEVEL SECURITY;
DROP FUNCTION IF EXISTS app_demo_token_hash();
"""
    )
    for name in ("mode", "max_messages_range", "messages_used_range", "tenant_or_legacy"):
        op.drop_constraint(op.f(f"ck_demo_link_{name}"), "demo_link", type_="check")
    op.drop_index(op.f("ix_demo_link_tenant_id"), table_name="demo_link")
    op.drop_constraint(op.f("fk_demo_link_tenant_id_tenant"), "demo_link", type_="foreignkey")
    for column in ("purged_at", "messages_used", "max_messages", "expires_at", "mode", "tenant_id"):
        op.drop_column("demo_link", column)
