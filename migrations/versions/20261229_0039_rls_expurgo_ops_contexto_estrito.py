"""Correções pós-primeira rodada de CI do hardening de RLS (follow-up imediato).

Achados que motivaram esta revisão (CI do PR #104):

1. APPEND_ONLY com excesso de zelo: os gatilhos criados na 0038 bloqueavam ATÉ o papel
   ``rentaldesk_ops``, quebrando os expurgos legítimos de retenção cobertos pelos testes
   "...e_expurgo_com_papel_de_operacoes" (decision_ledger, atribuicao_eventos,
   qr_telemetry_events). Solução: função de recusa própria com allowlist nominal mínimo:
   ``rentaldesk_ops`` (expurgo programado) e ``postgres`` (manutenção/E2E).
2. Funções de contexto voltam ao contrato estrito original: valor malformado gera erro
   explícito de sintaxe (cobrado por ``test_invalid_tenant_setting_fails_closed``);
   apenas valor ausente/vazio retorna NULL em silêncio (falha fechada silenciosa).

Reversível: o downgrade reconstrói exatamente o estado da revisão 0038.

Revisão: 20261229_0039 (revisões 0038 -> 0039).
"""

from alembic import op

# Revisões: strings curtas seguem o padrão do repositório (0038, 0037, ...).
revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | None = None
depends_on: str | None = None

# Tabelas append-only protegidas (mesmo conjunto da revisão 0038).
APPEND_ONLY_TABLES: tuple[str, ...] = (
    "decision_ledger",
    "cost_events",
    "atribuicao_eventos",
    "qr_telemetry_events",
    "sync_runs",
)


def _criar_funcao_permissiva() -> None:
    """Recusa mutações para todos, exceto o allowlist nominal de manutenção."""
    op.execute(
        """
CREATE OR REPLACE FUNCTION public.reject_mutation_except_ops()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path = pg_catalog, public
AS $fn$
    BEGIN
        IF current_user IN ('rentaldesk_ops', 'postgres') THEN
            RETURN COALESCE(NEW, OLD);
        END IF;
        RAISE EXCEPTION '% é somente inclusão: % recusado', TG_TABLE_NAME, TG_OP
            USING ERRCODE = '42501';
    END;
$fn$;
        """
    )


def _apontar_gatilhos(funcao: str) -> None:
    """Reaponta os 10 gatilhos (linha + truncate) das tabelas append-only."""
    for tabela in APPEND_ONLY_TABLES:
        sql = (
            f"DROP TRIGGER IF EXISTS {tabela}_immutable ON public.{tabela};\n"
            f"CREATE TRIGGER {tabela}_immutable\n"
            f"    BEFORE DELETE OR UPDATE ON public.{tabela}\n"
            f"    FOR EACH ROW EXECUTE FUNCTION public.{funcao}();\n"
            f"DROP TRIGGER IF EXISTS {tabela}_no_truncate ON public.{tabela};\n"
            f"CREATE TRIGGER {tabela}_no_truncate\n"
            f"    BEFORE TRUNCATE ON public.{tabela}\n"
            f"    FOR EACH STATEMENT EXECUTE FUNCTION public.{funcao}();"
        )
        op.execute(sql)


def _funcoes_contexto_estritas() -> None:
    """Contrato estrito: cast direto; só vazio/ausente => NULL."""
    op.execute(
        """
CREATE OR REPLACE FUNCTION public.app_current_tenant()
 RETURNS uuid
 LANGUAGE sql
 STABLE PARALLEL SAFE
 SET search_path = pg_catalog, public
AS $fn$
    SELECT NULLIF(current_setting('app.current_tenant_id', true), '')::uuid;
$fn$;
CREATE OR REPLACE FUNCTION public.app_current_user()
 RETURNS uuid
 LANGUAGE sql
 STABLE PARALLEL SAFE
 SET search_path = pg_catalog, public
AS $fn$
    SELECT NULLIF(current_setting('app.current_user_id', true), '')::uuid;
$fn$;
        """
    )


def upgrade() -> None:
    _criar_funcao_permissiva()
    _apontar_gatilhos("reject_mutation_except_ops")
    _funcoes_contexto_estritas()


def downgrade() -> None:
    # Restaura o comportamento anterior (0038): gatilhos apontando para reject_change().
    _apontar_gatilhos("reject_change")
    op.execute("DROP FUNCTION IF EXISTS public.reject_mutation_except_ops()")
    op.execute(
        """
CREATE OR REPLACE FUNCTION public.app_current_tenant()
 RETURNS uuid
 LANGUAGE sql
 STABLE PARALLEL SAFE
 SET search_path = pg_catalog, public
AS $fn$
    SELECT CASE
               WHEN v ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-'
                    '[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
               THEN v::uuid
               ELSE NULL
           END
      FROM (SELECT current_setting('app.current_tenant_id', true) AS v) s;
$fn$;
CREATE OR REPLACE FUNCTION public.app_current_user()
 RETURNS uuid
 LANGUAGE sql
 STABLE PARALLEL SAFE
 SET search_path = pg_catalog, public
AS $fn$
    SELECT CASE
               WHEN v ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-'
                    '[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
               THEN v::uuid
               ELSE NULL
           END
      FROM (SELECT current_setting('app.current_user_id', true) AS v) s;
$fn$;
        """
    )
