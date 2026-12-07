"""canais de atendimento por imobiliária: WhatsApp, Telegram e (futuro) web (D061)

`tenant_channel` (RLS como as demais tabelas de negócio): liga/desliga por canal, token do bot
e segredo do webhook cifrados pela aplicação, `config_json` (ex.: chats autorizados no piloto).
`tenant_route` aceita o canal `telegram` (o `external_id` é o id da linha em `tenant_channel`,
sem segredo). `contact` ganha o canal e o id do usuário no canal (Telegram: `chat.id`).
WhatsApp sem linha em `tenant_channel` segue ativo: nada muda para quem já usa.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-06 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

POLICY = """
ALTER TABLE tenant_channel ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_channel FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tenant_channel
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


def upgrade() -> None:
    op.create_table(
        "tenant_channel",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("external_account_id", sa.String(length=64), nullable=True),
        sa.Column("bot_username", sa.String(length=64), nullable=True),
        sa.Column("credentials_enc", sa.LargeBinary(), nullable=True),
        sa.Column("webhook_secret_enc", sa.LargeBinary(), nullable=True),
        sa.Column("webhook_registered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "config_json", postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"), nullable=False,
        ),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_outbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "channel IN ('whatsapp', 'telegram', 'web')", name=op.f("ck_tenant_channel_channel")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(config_json) = 'object'", name=op.f("ck_tenant_channel_config_object")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name=op.f("fk_tenant_channel_tenant_id_tenant"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenant_channel")),
        sa.UniqueConstraint("tenant_id", "channel", name=op.f("uq_tenant_channel_tenant_id_channel")),
    )  # fmt: skip
    op.create_index(op.f("ix_tenant_channel_tenant_id"), "tenant_channel", ["tenant_id"])
    op.create_index(
        "uq_tenant_channel_account", "tenant_channel", ["channel", "external_account_id"],
        unique=True, postgresql_where=sa.text("external_account_id IS NOT NULL"),
    )  # fmt: skip
    op.execute(POLICY)

    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(
        op.f("ck_tenant_route_channel"), "tenant_route",
        "channel IN ('whatsapp', 'slug', 'telegram')",
    )  # fmt: skip

    op.add_column(
        "contact",
        sa.Column("channel", sa.String(length=20), server_default="whatsapp", nullable=False),
    )
    op.add_column("contact", sa.Column("channel_id", sa.UUID(), nullable=True))
    op.add_column("contact", sa.Column("external_user_id", sa.String(length=64), nullable=True))
    op.create_check_constraint(
        op.f("ck_contact_channel"), "contact", "channel IN ('whatsapp', 'telegram', 'web')"
    )
    op.create_foreign_key(
        op.f("fk_contact_channel_id_tenant_channel"), "contact", "tenant_channel",
        ["channel_id"], ["id"], ondelete="SET NULL",
    )  # fmt: skip
    op.create_index(
        "uq_contact_channel_user", "contact", ["tenant_id", "channel_id", "external_user_id"],
        unique=True, postgresql_where=sa.text("external_user_id IS NOT NULL"),
    )  # fmt: skip


def downgrade() -> None:
    # Contatos do Telegram não têm telefone: saem com as conversas (CASCADE) antes das colunas.
    op.execute("ALTER TABLE contact NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM contact WHERE channel <> 'whatsapp'")
    op.execute("ALTER TABLE contact FORCE ROW LEVEL SECURITY")
    op.drop_index("uq_contact_channel_user", table_name="contact")
    op.drop_constraint(op.f("fk_contact_channel_id_tenant_channel"), "contact", type_="foreignkey")
    op.drop_constraint(op.f("ck_contact_channel"), "contact", type_="check")
    op.drop_column("contact", "external_user_id")
    op.drop_column("contact", "channel_id")
    op.drop_column("contact", "channel")

    # FORCE RLS valeria também para o dono: sem tenant no contexto, o DELETE não veria nada.
    op.execute("ALTER TABLE tenant_route NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM tenant_route WHERE channel = 'telegram'")
    op.execute("ALTER TABLE tenant_route FORCE ROW LEVEL SECURITY")
    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(
        op.f("ck_tenant_route_channel"), "tenant_route", "channel IN ('whatsapp', 'slug')"
    )

    op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant_channel")
    op.drop_index("uq_tenant_channel_account", table_name="tenant_channel")
    op.drop_index(op.f("ix_tenant_channel_tenant_id"), table_name="tenant_channel")
    op.drop_table("tenant_channel")
