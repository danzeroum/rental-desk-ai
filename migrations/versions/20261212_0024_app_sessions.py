"""sessões e aparelhos do app móvel (D098)

- `app_session`: refresh token rotativo do app (só o hash do segredo), família por login.
- `app_device`: token de push do aparelho, cifrado pelo keyring; o hash serve de busca.
- As duas com RLS ENABLE + FORCE e a política `tenant_isolation` de sempre.
- `tenant_member.duty_status` (`online` | `pausa`, padrão `online`): plantão do app.
- `message.client_id` + índice único parcial `(tenant_id, client_id)`: envio idempotente.
- `block.note`: observação do bloqueio manual feito no app (fora da trilha imutável).
- Downgrade limpo para a 0023 (tabelas e colunas novas saem; nada antigo muda).

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-12 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_TABLES = ("app_session", "app_device")


def _rls(table: str) -> str:
    return f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {table}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


def _common(table: str) -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"),
                  nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f(f"fk_{table}_tenant_id_tenant"),
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"],
                                name=op.f(f"fk_{table}_user_id_app_user"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "app_session",
        *_common("app_session"),
        sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("user_agent", sa.String(length=200), nullable=True),
    )  # fmt: skip
    op.create_index(op.f("ix_app_session_tenant_id"), "app_session", ["tenant_id"])
    op.create_index("uq_app_session_secret_hash", "app_session", ["secret_hash"], unique=True)
    op.create_index("ix_app_session_family", "app_session", ["tenant_id", "family_id"])
    op.create_index(
        "ix_app_session_user_active", "app_session", ["tenant_id", "user_id"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )  # fmt: skip

    op.create_table(
        "app_device",
        *_common("app_device"),
        sa.Column("platform", sa.String(length=10), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_cipher", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("platform IN ('android', 'ios', 'macos')",
                           name=op.f("ck_app_device_platform")),
    )  # fmt: skip
    op.create_index(op.f("ix_app_device_tenant_id"), "app_device", ["tenant_id"])
    op.create_index("uq_app_device_token", "app_device", ["tenant_id", "token_hash"], unique=True)

    for table in NEW_TABLES:
        op.execute(_rls(table))

    op.add_column(
        "tenant_member",
        sa.Column("duty_status", sa.String(length=10), server_default="online", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_tenant_member_duty_status"), "tenant_member", "duty_status IN ('online', 'pausa')"
    )

    op.add_column("message", sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index(
        "uq_message_client_id", "message", ["tenant_id", "client_id"], unique=True,
        postgresql_where=sa.text("client_id IS NOT NULL"),
    )  # fmt: skip


    op.add_column("block", sa.Column("note", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("block", "note")
    op.drop_index("uq_message_client_id", table_name="message")
    op.drop_column("message", "client_id")
    op.drop_constraint(op.f("ck_tenant_member_duty_status"), "tenant_member", type_="check")
    op.drop_column("tenant_member", "duty_status")
    for table in reversed(NEW_TABLES):
        # Políticas e RLS saem junto com a tabela (DROP TABLE); nada fica para trás.
        op.drop_table(table)
