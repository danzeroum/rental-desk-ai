"""Chat embutido na Ficha Web: telemetria (D139, PR-C2)

- `share_counter.event_type` passa a aceitar os três eventos da Ficha Web: `gallery_swiped`,
  `faq_chip_clicked` e `handoff_cta_clicked` (agregado diário, sem IP, sem texto, sem sessão).
- `FORCE ROW LEVEL SECURITY` reafirmado na tabela (idempotente): a troca do CHECK não mexe na
  política `tenant_isolation`.
- Downgrade para a 0035: apaga só as linhas dos três eventos novos (o CHECK antigo as recusaria)
  e volta o CHECK anterior; o FORCE sai e volta dentro da mesma transação (como na 0023).

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-27 12:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABELA = "share_counter"
CHECK = "ck_share_counter_event_type"
ANTIGOS = "'view', 'preview_social', 'click_whatsapp', 'click_site', 'fallback_view'"
NOVOS = "'gallery_swiped', 'faq_chip_clicked', 'handoff_cta_clicked'"


def upgrade() -> None:
    op.drop_constraint(op.f(CHECK), TABELA, type_="check")
    op.create_check_constraint(op.f(CHECK), TABELA, f"event_type IN ({ANTIGOS}, {NOVOS})")
    op.execute(f"ALTER TABLE {TABELA} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    # FORCE RLS vale também para o dono: sem tenant no contexto, o DELETE não veria nada. Mesma
    # saída da 0023, dentro da transação da migração (o FORCE volta antes do commit).
    op.execute(f"ALTER TABLE {TABELA} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"DELETE FROM {TABELA} WHERE event_type IN ({NOVOS})")  # noqa: S608 - constantes
    op.drop_constraint(op.f(CHECK), TABELA, type_="check")
    op.create_check_constraint(op.f(CHECK), TABELA, f"event_type IN ({ANTIGOS})")
    op.execute(f"ALTER TABLE {TABELA} FORCE ROW LEVEL SECURITY")
