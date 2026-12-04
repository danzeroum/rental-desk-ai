"""reserva da mensagem de entrada pelo worker (idempotência do turno)

Um worker reserva as mensagens que vai responder (`processing_started_at`) numa operação atômica
antes de chamar a IA; outro worker que receba o mesmo trabalho (reentrega da fila depois de uma
IA lenta) não acha nada a reservar e não responde de novo. Reserva velha (worker que caiu)
expira e pode ser retomada.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-05 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "message", sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("message", "processing_started_at")
