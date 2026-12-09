"""chat do site (webchat): rota pública pela chave do canal (D082)

`tenant_route` passa a aceitar o canal `web`. O `external_id` é a chave pública do canal
(`wc_…`, gerada no painel e embutida no script do site), nunca o id interno da imobiliária.
A linha do canal (`tenant_channel`, canal `web`) já era aceita desde a migração 0015, assim
como `contact.channel = 'web'`.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-09 09:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(
        op.f("ck_tenant_route_channel"), "tenant_route",
        "channel IN ('whatsapp', 'slug', 'telegram', 'web')",
    )  # fmt: skip


def downgrade() -> None:
    op.execute("ALTER TABLE tenant_route NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM tenant_route WHERE channel = 'web'")
    op.execute("ALTER TABLE tenant_route FORCE ROW LEVEL SECURITY")
    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(
        op.f("ck_tenant_route_channel"), "tenant_route",
        "channel IN ('whatsapp', 'slug', 'telegram')",
    )  # fmt: skip
