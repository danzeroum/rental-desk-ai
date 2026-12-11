"""aviso de espera ao hóspede retido fora da janela de 24 h (D096)

- `handoff.guest_notice_blocked_at`: aos 60 min comerciais o aviso ao hóspede é texto livre;
  se a última mensagem dele tem mais de 24 h, a Cloud API não permite enviá-lo. O aviso fica
  retido, a equipe vê no cartão da passagem e ele sai se o cliente voltar a escrever.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-11 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "handoff",
        sa.Column("guest_notice_blocked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("handoff", "guest_notice_blocked_at")
