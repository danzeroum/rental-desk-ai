"""perfil institucional da imobiliária (D058)

`tenant.institutional_profile` (JSONB): endereço, horário de atendimento, telefone, CRECI e
região atendida, para o assistente responder perguntas institucionais sem passar ao corretor.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-05 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column(
            "institutional_profile", postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"), nullable=False,
        ),
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_tenant_institutional_profile_object"), "tenant",
        "jsonb_typeof(institutional_profile) = 'object'",
    )  # fmt: skip
    # O app só altera colunas liberadas uma a uma (migração 0001): o gestor edita o perfil.
    op.execute("GRANT UPDATE (institutional_profile) ON tenant TO rentaldesk_app")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (institutional_profile) ON tenant FROM rentaldesk_app")
    op.drop_constraint(op.f("ck_tenant_institutional_profile_object"), "tenant", type_="check")
    op.drop_column("tenant", "institutional_profile")
