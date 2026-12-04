"""status de entrega simulada (simulador do operador)

Respostas a telefones fictícios do simulador (`+55 00 99999-0xxx`) são gravadas como
`simulated`: ficam na conversa e na trilha, mas nunca são enviadas à Meta.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-04 12:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_message_delivery_status"


def upgrade() -> None:
    op.drop_constraint(op.f(_NAME), "message", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "message",
        "delivery_status IS NULL OR delivery_status IN "
        "('sent', 'delivered', 'read', 'failed', 'simulated')",
    )


def downgrade() -> None:
    op.execute("UPDATE message SET delivery_status = NULL WHERE delivery_status = 'simulated'")
    op.drop_constraint(op.f(_NAME), "message", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "message",
        "delivery_status IS NULL OR delivery_status IN ('sent', 'delivered', 'read', 'failed')",
    )
