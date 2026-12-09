"""gestão de imobiliárias pelo operador no painel (D084)

O operador cria imobiliárias e muda a situação delas pelo painel, com o papel da aplicação (sem
BYPASSRLS) e sem o papel de operação no processo `app`:

- `tenant_operator_insert`: só um operador ativo, identificado em `app.current_user_id` (a mesma
  função da leitura, migração 0005), insere em `tenant`; a política restritiva
  `tenant_insert_requires_operator` garante que nenhuma outra (como `tenant_isolation`) abra o
  INSERT para quem não é operador. Alterar uma imobiliária continua sob a
  política normal (`tenant_isolation`, com o contexto dela), como o gestor já faz.
- `rentaldesk_app` ganha INSERT em `tenant` e UPDATE nas colunas da suspensão.
- Trava `tenant_suspension_guard`: com o papel da aplicação, entrar na suspensão ou sair dela só
  com operador identificado. O gestor (política `tenant_isolation`) não se reativa sozinho.
- Colunas `status_before_suspension` (para reativar no estado em que estava) e `suspended_at`.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-09 15:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE POLICY tenant_operator_insert ON tenant FOR INSERT
  WITH CHECK (app_current_user_is_operator());
-- Restritiva (AND com as demais): sem ela, `tenant_isolation` (FOR ALL) deixaria uma sessão
-- comum inserir uma imobiliária com o id do próprio contexto.
CREATE POLICY tenant_insert_requires_operator ON tenant AS RESTRICTIVE FOR INSERT
  WITH CHECK (app_current_user_is_operator());
GRANT INSERT ON tenant TO rentaldesk_app;
GRANT UPDATE (status_before_suspension, suspended_at) ON tenant TO rentaldesk_app;

CREATE FUNCTION tenant_suspension_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF current_user = 'rentaldesk_app'
     AND NEW.status IS DISTINCT FROM OLD.status
     AND 'suspended' IN (OLD.status, NEW.status)
     AND NOT app_current_user_is_operator() THEN
    RAISE EXCEPTION 'só o operador suspende ou reativa uma imobiliária'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER tenant_suspension_guard BEFORE UPDATE OF status ON tenant
  FOR EACH ROW EXECUTE FUNCTION tenant_suspension_guard();
"""

DOWNGRADE = """
DROP TRIGGER IF EXISTS tenant_suspension_guard ON tenant;
DROP FUNCTION IF EXISTS tenant_suspension_guard();
REVOKE INSERT ON tenant FROM rentaldesk_app;
DROP POLICY IF EXISTS tenant_insert_requires_operator ON tenant;
DROP POLICY IF EXISTS tenant_operator_insert ON tenant;
"""


def upgrade() -> None:
    op.add_column("tenant", sa.Column("status_before_suspension", sa.String(20), nullable=True))
    op.add_column("tenant", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f("ck_tenant_status_before_suspension"), "tenant",
        "status_before_suspension IS NULL OR status_before_suspension IN "
        "('onboarding', 'shadow', 'active')",
    )  # fmt: skip
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
    op.drop_constraint(op.f("ck_tenant_status_before_suspension"), "tenant", type_="check")
    op.drop_column("tenant", "suspended_at")
    op.drop_column("tenant", "status_before_suspension")
