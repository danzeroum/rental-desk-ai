"""agenda externa do corretor (Google Agenda) e recusa com nova oferta (D089)

- `calendar_connection`: uma agenda externa por recurso (corretor). Tokens OAuth cifrados com
  `Keyring` (AES-GCM, contexto = tenant + recurso), validade, escopos concedidos e situação
  (`connected` / `expired`). RLS `tenant_isolation`, como as demais tabelas de negócio.
- `booking.external_event_id`: id do evento criado na agenda externa na confirmação (evita
  duplicar se a confirmação se repetir; permite apagar quando a visita é desmarcada).
- `booking.declined_by`: corretor que recusou o horário (conta as novas ofertas da passagem).

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-09 22:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "calendar_connection",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.String(20), server_default="google", nullable=False),
        sa.Column("calendar_id", sa.String(200), server_default="primary", nullable=False),
        sa.Column("access_token_enc", sa.LargeBinary(), nullable=False),
        sa.Column("refresh_token_enc", sa.LargeBinary(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scopes", sa.String(500), nullable=False),
        sa.Column("status", sa.String(12), server_default="connected", nullable=False),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("connected_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.CheckConstraint("provider IN ('google')", name=op.f("ck_calendar_connection_provider")),
        sa.CheckConstraint("status IN ('connected', 'expired')",
                           name=op.f("ck_calendar_connection_status")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], ondelete="RESTRICT",
                                name=op.f("fk_calendar_connection_tenant_id_tenant")),
        sa.ForeignKeyConstraint(["resource_id"], ["resource.id"], ondelete="CASCADE",
                                name=op.f("fk_calendar_connection_resource_id_resource")),
        sa.ForeignKeyConstraint(["connected_by"], ["app_user.id"], ondelete="SET NULL",
                                name=op.f("fk_calendar_connection_connected_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calendar_connection")),
        sa.UniqueConstraint("tenant_id", "resource_id",
                            name=op.f("uq_calendar_connection_tenant_id_resource_id")),
    )  # fmt: skip
    op.create_index(op.f("ix_calendar_connection_tenant_id"), "calendar_connection", ["tenant_id"])
    op.execute("""
ALTER TABLE calendar_connection ENABLE ROW LEVEL SECURITY;
ALTER TABLE calendar_connection FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON calendar_connection
  USING (tenant_id = app_current_tenant()) WITH CHECK (tenant_id = app_current_tenant());
""")
    op.add_column("booking", sa.Column("external_event_id", sa.String(256), nullable=True))
    op.add_column("booking", sa.Column("declined_by", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_booking_declined_by_app_user"), "booking", "app_user", ["declined_by"], ["id"],
        ondelete="SET NULL",
    )  # fmt: skip


def downgrade() -> None:
    op.drop_constraint(op.f("fk_booking_declined_by_app_user"), "booking", type_="foreignkey")
    op.drop_column("booking", "declined_by")
    op.drop_column("booking", "external_event_id")
    op.drop_table("calendar_connection")
