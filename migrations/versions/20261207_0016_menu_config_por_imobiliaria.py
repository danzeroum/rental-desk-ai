"""menu_config: cardápio numérico configurável por imobiliária (D064)

Coluna JSONB em `tenant` com as opções ativas do menu de atendimento (números e rótulos).
Sem configuração, vale o padrão limpo do domínio (`app/domain/menu.py`, 5 opções): o motor
lê este JSON e monta as opções sem chamar a IA.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-07 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column(
            "menu_config", postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"), nullable=False,
        ),
    )  # fmt: skip
    # O app só altera colunas liberadas uma a uma (migração 0001): gestor configura o cardápio.
    op.execute("GRANT UPDATE (menu_config) ON tenant TO rentaldesk_app")


def downgrade() -> None:
    op.drop_column("tenant", "menu_config")
