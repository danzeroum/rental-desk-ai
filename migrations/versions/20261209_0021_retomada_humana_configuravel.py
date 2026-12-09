"""retomada humana configurável: minutos de silêncio após resposta pelo app (D087)

`tenant.human_takeover_minutes`: quanto tempo o assistente fica em silêncio numa conversa depois
que alguém da imobiliária responde direto pelo app WhatsApp Business (eco). Padrão 1440 (24 h,
como o RF11 já fazia); opções fechadas no CHECK.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-09 20:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column("human_takeover_minutes", sa.Integer(), server_default="1440", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_tenant_human_takeover_minutes"), "tenant",
        "human_takeover_minutes IN (30, 60, 120, 240, 1440)",
    )  # fmt: skip
    op.execute("GRANT UPDATE (human_takeover_minutes) ON tenant TO rentaldesk_app")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_tenant_human_takeover_minutes"), "tenant", type_="check")
    op.drop_column("tenant", "human_takeover_minutes")
