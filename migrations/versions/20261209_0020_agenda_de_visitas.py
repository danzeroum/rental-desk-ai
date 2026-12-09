"""agenda de visitas: recurso, regras de disponibilidade e agendamentos (D085)

Modelo genérico de disponibilidade, usado primeiro pela visita ao imóvel:

- `resource`: quem tem agenda (hoje o corretor, ligado ao vínculo `tenant_member`).
- `availability_rule`: turno semanal (`weekly`) ou bloqueio (`block`) do corretor ou do imóvel.
- `booking`: pré-agendamento (`hold`, com validade) → `confirmed` pelo corretor, `cancelled` ou
  `expired`. A sobreposição é recusada pela aplicação dentro da transação, com trava da linha do
  recurso e trava por imóvel (o banco não tem `btree_gist`, e o papel dono das migrações não cria
  extensões).
- `tenant.agenda_config` (JSONB) com os padrões ajustáveis; `tenant_route` aceita `ical`, para o
  link de assinatura da agenda do corretor achar a imobiliária sem RLS global.

RLS (`tenant_isolation`) nas três tabelas, como as demais tabelas de negócio; os privilégios
de DML vêm dos privilégios padrão do dono (deploy/postgres/init-roles.sh), como na 0015.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-09 18:00:00+00:00
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("resource", "availability_rule", "booking")


def _timestamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    ]  # fmt: skip


def _tenant(table: str) -> list[Any]:
    return [
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], ondelete="RESTRICT",
                                name=op.f(f"fk_{table}_tenant_id_tenant")),  # fmt: skip
    ]


def upgrade() -> None:
    op.create_table(
        "resource",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        *_tenant("resource"),
        sa.Column("kind", sa.String(20), server_default="broker", nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("ical_token_hash", sa.String(64), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("kind IN ('broker')", name=op.f("ck_resource_kind")),
        sa.ForeignKeyConstraint(["member_id"], ["tenant_member.id"], ondelete="SET NULL",
                                name=op.f("fk_resource_member_id_tenant_member")),  # fmt: skip
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resource")),
        sa.UniqueConstraint("ical_token_hash", name=op.f("uq_resource_ical_token_hash")),
    )
    op.create_index(op.f("ix_resource_tenant_id"), "resource", ["tenant_id"])
    op.create_index("uq_resource_member", "resource", ["tenant_id", "member_id"], unique=True,
                    postgresql_where=sa.text("member_id IS NOT NULL"))  # fmt: skip

    op.create_table(
        "availability_rule",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        *_tenant("availability_rule"),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=True),
        sa.Column("property_code", sa.String(40), nullable=True),
        sa.Column("weekday", sa.SmallInteger(), nullable=True),
        sa.Column("start_time", sa.Time(), nullable=True),
        sa.Column("end_time", sa.Time(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(120), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("kind IN ('weekly', 'block')", name=op.f("ck_availability_rule_kind")),
        sa.CheckConstraint(
            "kind <> 'weekly' OR (resource_id IS NOT NULL AND weekday BETWEEN 0 AND 6 "
            "AND start_time IS NOT NULL AND end_time IS NOT NULL AND start_time < end_time)",
            name=op.f("ck_availability_rule_weekly_fields"),
        ),
        sa.CheckConstraint(
            "kind <> 'block' OR (starts_at IS NOT NULL AND ends_at IS NOT NULL "
            "AND starts_at < ends_at AND (resource_id IS NOT NULL OR property_code IS NOT NULL))",
            name=op.f("ck_availability_rule_block_fields"),
        ),
        sa.ForeignKeyConstraint(["resource_id"], ["resource.id"], ondelete="CASCADE",
                                name=op.f("fk_availability_rule_resource_id_resource")),  # fmt: skip
        sa.PrimaryKeyConstraint("id", name=op.f("pk_availability_rule")),
    )
    op.create_index(op.f("ix_availability_rule_tenant_id"), "availability_rule", ["tenant_id"])
    op.create_index("ix_availability_rule_resource", "availability_rule",
                    ["tenant_id", "resource_id"])  # fmt: skip
    op.create_index("ix_availability_rule_property", "availability_rule",
                    ["tenant_id", "property_code"],
                    postgresql_where=sa.text("property_code IS NOT NULL"))  # fmt: skip

    op.create_table(
        "booking",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        *_tenant("booking"),
        sa.Column("resource_id", sa.UUID(), nullable=False),
        sa.Column("property_code", sa.String(40), nullable=True),
        sa.Column("conversation_id", sa.UUID(), nullable=True),
        sa.Column("handoff_id", sa.UUID(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), server_default="hold", nullable=False),
        sa.Column("hold_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.UUID(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("status IN ('hold', 'confirmed', 'cancelled', 'expired')",
                           name=op.f("ck_booking_status")),  # fmt: skip
        sa.CheckConstraint("starts_at < ends_at", name=op.f("ck_booking_interval")),
        sa.CheckConstraint("status <> 'hold' OR hold_expires_at IS NOT NULL",
                           name=op.f("ck_booking_hold_expiry")),  # fmt: skip
        sa.CheckConstraint("status <> 'confirmed' OR confirmed_at IS NOT NULL",
                           name=op.f("ck_booking_confirmed_recorded")),  # fmt: skip
        sa.ForeignKeyConstraint(["resource_id"], ["resource.id"], ondelete="RESTRICT",
                                name=op.f("fk_booking_resource_id_resource")),  # fmt: skip
        sa.ForeignKeyConstraint(["conversation_id"], ["conversation.id"], ondelete="SET NULL",
                                name=op.f("fk_booking_conversation_id_conversation")),  # fmt: skip
        sa.ForeignKeyConstraint(["handoff_id"], ["handoff.id"], ondelete="SET NULL",
                                name=op.f("fk_booking_handoff_id_handoff")),  # fmt: skip
        sa.ForeignKeyConstraint(["confirmed_by"], ["app_user.id"], ondelete="SET NULL",
                                name=op.f("fk_booking_confirmed_by_app_user")),  # fmt: skip
        sa.PrimaryKeyConstraint("id", name=op.f("pk_booking")),
    )
    op.create_index(op.f("ix_booking_tenant_id"), "booking", ["tenant_id"])
    active = sa.text("status IN ('hold', 'confirmed')")
    op.create_index("ix_booking_resource_active", "booking",
                    ["tenant_id", "resource_id", "starts_at"], postgresql_where=active)  # fmt: skip
    op.create_index("ix_booking_property_active", "booking",
                    ["tenant_id", "property_code", "starts_at"], postgresql_where=active)  # fmt: skip
    op.create_index("ix_booking_hold_expiry", "booking", ["hold_expires_at"],
                    postgresql_where=sa.text("status = 'hold'"))  # fmt: skip

    for table in TABLES:
        op.execute(f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {table}
  USING (tenant_id = app_current_tenant()) WITH CHECK (tenant_id = app_current_tenant());
""")  # noqa: S608 - nome de tabela fixo, sem entrada externa

    op.add_column("tenant", sa.Column(
        "agenda_config", postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'{}'"), nullable=False,
    ))  # fmt: skip
    op.execute("GRANT UPDATE (agenda_config) ON tenant TO rentaldesk_app")
    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(
        op.f("ck_tenant_route_channel"), "tenant_route",
        "channel IN ('whatsapp', 'slug', 'telegram', 'web', 'ical')",
    )  # fmt: skip


def downgrade() -> None:
    op.execute("ALTER TABLE tenant_route NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM tenant_route WHERE channel = 'ical'")
    op.execute("ALTER TABLE tenant_route FORCE ROW LEVEL SECURITY")
    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(
        op.f("ck_tenant_route_channel"), "tenant_route",
        "channel IN ('whatsapp', 'slug', 'telegram', 'web')",
    )  # fmt: skip
    op.drop_column("tenant", "agenda_config")
    for table in reversed(TABLES):
        op.drop_table(table)
