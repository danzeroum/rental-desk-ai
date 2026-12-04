"""modalidades: temporada, locação anual e venda (D052)

Imobiliária: quais modalidades atende (`tenant.modalities`, padrão só temporada, como era).
Imóvel: em quais modalidades é oferecido, tipo, preço de venda, aluguel mensal, condomínio,
IPTU (por mês) e mobiliado. Capacidade passa a ser obrigatória só para temporada; venda exige
o preço e locação anual o aluguel. Imóveis e imobiliárias existentes ficam só com temporada.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-04 18:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MODALITIES_CHECK = (
    "cardinality(modalities) >= 1 AND "
    "modalities <@ ARRAY['temporada', 'locacao_anual', 'venda']::varchar[]"
)
PROPERTY_CHECKS = {
    "season_has_capacity": "max_guests IS NOT NULL OR NOT ('temporada' = ANY(modalities))",
    "sale_has_price": "sale_price_cents IS NOT NULL OR NOT ('venda' = ANY(modalities))",
    "rent_has_price": "monthly_rent_cents IS NOT NULL OR NOT ('locacao_anual' = ANY(modalities))",
    "property_type": (
        "property_type IS NULL OR property_type IN ('casa', 'apartamento', 'terreno', 'comercial')"
    ),
    "money_non_negative": (
        "coalesce(sale_price_cents, 0) >= 0 AND coalesce(monthly_rent_cents, 0) >= 0 AND "
        "coalesce(condo_fee_cents, 0) >= 0 AND coalesce(iptu_cents, 0) >= 0"
    ),
}
MONEY_COLUMNS = ("sale_price_cents", "monthly_rent_cents", "condo_fee_cents", "iptu_cents")


def _modalities_column() -> sa.Column:
    return sa.Column(
        "modalities", postgresql.ARRAY(sa.String(length=20)),
        server_default=sa.text("'{temporada}'"), nullable=False,
    )  # fmt: skip


def upgrade() -> None:
    op.add_column("tenant", _modalities_column())
    op.create_check_constraint(op.f("ck_tenant_modalities"), "tenant", MODALITIES_CHECK)
    # O app só altera colunas liberadas uma a uma (migração 0001): gestor muda as modalidades.
    op.execute("GRANT UPDATE (modalities) ON tenant TO rentaldesk_app")

    op.add_column("property", _modalities_column())
    op.add_column("property", sa.Column("property_type", sa.String(length=20), nullable=True))
    for column in MONEY_COLUMNS:
        op.add_column("property", sa.Column(column, sa.BigInteger(), nullable=True))
    op.add_column("property", sa.Column("furnished", sa.Boolean(), nullable=True))
    op.alter_column("property", "max_guests", existing_type=sa.Integer(), nullable=True)
    op.drop_constraint(op.f("ck_property_max_guests_positive"), "property", type_="check")
    op.create_check_constraint(
        op.f("ck_property_max_guests_positive"), "property", "max_guests IS NULL OR max_guests > 0"
    )
    op.create_check_constraint(op.f("ck_property_modalities"), "property", MODALITIES_CHECK)
    for name, condition in PROPERTY_CHECKS.items():
        op.create_check_constraint(op.f(f"ck_property_{name}"), "property", condition)


def downgrade() -> None:
    # Imóveis só de venda/locação não têm capacidade: não cabem no esquema antigo.
    # RLS forçado: o dono só enxerga as linhas sem filtro de tenant com FORCE desligado (como 0005).
    op.execute("ALTER TABLE property NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM property WHERE max_guests IS NULL")
    op.execute("ALTER TABLE property FORCE ROW LEVEL SECURITY")
    for name in PROPERTY_CHECKS:
        op.drop_constraint(op.f(f"ck_property_{name}"), "property", type_="check")
    op.drop_constraint(op.f("ck_property_modalities"), "property", type_="check")
    op.drop_constraint(op.f("ck_property_max_guests_positive"), "property", type_="check")
    op.create_check_constraint(
        op.f("ck_property_max_guests_positive"), "property", "max_guests > 0"
    )
    op.alter_column("property", "max_guests", existing_type=sa.Integer(), nullable=False)
    for column in ("furnished", *MONEY_COLUMNS, "property_type", "modalities"):
        op.drop_column("property", column)
    op.execute("REVOKE UPDATE (modalities) ON tenant FROM rentaldesk_app")
    op.drop_constraint(op.f("ck_tenant_modalities"), "tenant", type_="check")
    op.drop_column("tenant", "modalities")
