"""resumo executivo congelado do test-drive (D119)

- `demo_link.summary_snapshot` (JSONB, anulável): o resumo do link calculado pela mesma função
  da tela ao vivo e gravado na transação do expurgo, antes de apagar as conversas. Só
  contagens, códigos e títulos de imóvel do catálogo: nenhum dado pessoal.
- Links já expurgados antes desta migração ficam com `NULL` (a tela diz "indisponível").
- Sem política nova: a linha continua sob as políticas de `demo_link` da 0026.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-18 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "demo_link",
        sa.Column("summary_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("demo_link", "summary_snapshot")
