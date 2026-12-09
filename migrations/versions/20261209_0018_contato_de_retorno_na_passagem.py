"""contato de retorno na passagem: canais sem retorno pela conversa (D083)

No chat do site e no Telegram o corretor não consegue chamar o cliente depois; a passagem pede um
WhatsApp ou telefone só para esse retorno. O número fica na própria passagem (`callback_phone`,
E.164) e sai na retenção e na exclusão do titular (apagar o contato apaga a passagem em cascata).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("handoff", sa.Column("callback_phone", sa.String(length=20), nullable=True))
    op.add_column(
        "handoff", sa.Column("callback_phone_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("handoff", "callback_phone_at")
    op.drop_column("handoff", "callback_phone")
