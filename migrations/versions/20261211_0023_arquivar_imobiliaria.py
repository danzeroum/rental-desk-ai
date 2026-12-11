"""arquivar imobiliária (D097)

A imobiliária suspensa pode ser arquivada pelo operador: sai da lista de trabalho (Saúde) e
mantém o mesmo isolamento da suspensa. Nada é apagado.

- `tenant.status` aceita `archived`; coluna `archived_at`.
- `rentaldesk_app` ganha UPDATE em `archived_at`.
- A trava `tenant_suspension_guard` passa a cobrir `archived`: entrar ou sair do arquivamento
  (como da suspensão) só com operador identificado.
- Downgrade: as arquivadas voltam a `suspended` (a situação anterior à D097) antes da
  restrição antiga ser restaurada.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-11 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS_NEW = "status IN ('onboarding', 'shadow', 'active', 'suspended', 'archived')"
STATUS_OLD = "status IN ('onboarding', 'shadow', 'active', 'suspended')"


def _guard(condition: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION tenant_suspension_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF current_user = 'rentaldesk_app'
     AND NEW.status IS DISTINCT FROM OLD.status
     AND ({condition})
     AND NOT app_current_user_is_operator() THEN
    RAISE EXCEPTION 'só o operador suspende ou reativa uma imobiliária'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
"""


GUARD_NEW = "OLD.status IN ('suspended', 'archived') OR NEW.status IN ('suspended', 'archived')"
GUARD_OLD = "'suspended' IN (OLD.status, NEW.status)"


def upgrade() -> None:
    op.add_column("tenant", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint(op.f("ck_tenant_status"), "tenant", type_="check")
    op.create_check_constraint(op.f("ck_tenant_status"), "tenant", STATUS_NEW)
    op.execute("GRANT UPDATE (archived_at) ON tenant TO rentaldesk_app")
    op.execute(_guard(GUARD_NEW))


def downgrade() -> None:
    op.execute(_guard(GUARD_OLD))
    # FORCE RLS valeria também para o dono: sem tenant no contexto, o UPDATE não veria nada.
    op.execute("ALTER TABLE tenant NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE tenant SET status = 'suspended' WHERE status = 'archived'")
    op.execute("ALTER TABLE tenant FORCE ROW LEVEL SECURITY")
    op.drop_constraint(op.f("ck_tenant_status"), "tenant", type_="check")
    op.create_check_constraint(op.f("ck_tenant_status"), "tenant", STATUS_OLD)
    op.execute("REVOKE UPDATE (archived_at) ON tenant FROM rentaldesk_app")
    op.drop_column("tenant", "archived_at")
