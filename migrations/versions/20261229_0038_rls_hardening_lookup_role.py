"""Hardening real de RLS: política de rota sem wildcard, gatilhos append-only.

Auditoria btv-rls-kit (D104, relatório da rodada) -> correções desta revisão:

1. PERMISSIVE_WILDCARD_POLICY em tenant_route: a leitura usava USING (true). Substituída por
   política dupla: leitura pelo tenant da sessão (GUC app.current_tenant_id) OU leitor de
   resolução pré-autenticação limitado à chave exata do par (channel, external_id) via
   GUC transacional app.route_lookup_key ('canal|identificador'). Mesmo padrão já auditado
   em demo_link/token_session (app.demo_token_hash): falha fechada quando ausente/malformado;
   nunca permite listagem geral nem enumeração.
2. app_current_tenant()/app_current_user(): ganharam SET search_path = pg_catalog, public
   e parse tolerante - entrada ausente/vazia/espaços/malformada devolve NULL (falha fechada),
   nunca lança exceção.
3. APPEND_ONLY_MUTABLE: gatilhos BEFORE UPDATE OR DELETE (+ bloqueio de TRUNCATE, como em
   audit_log) em decision_ledger, cost_events, atribuicao_eventos, qr_telemetry_events
   e sync_runs (o motor VRSync declara essas tabelas como apendice-somente).
4. WEAK_AUTH_METHOD: tratado fora deste arquivo (compose/CI/e2e passam a exigir
   scram-sha-256).
5. ROLE_BYPASSRLS (rentaldesk_ops): mantido por decisão documentada (uso estritamente
   administrativo/interno - scheduler/CLI/ops); detalhado no manifesto e no PR.

Notas estruturais (registradas no PR):
- app_user permanece diretório global SEM coluna de tenant (identidade única por e-mail,
  operadores globais e membros via tenant_member). Mitigação aplicada: REVOKE do DELETE
  físico para rentaldesk_app (desativação lógica via is_active; nenhum DELETE existe no
  repo) e concessões mínimas preparadas para o papel de leitura estreita.
- O papel rentaldesk_lookup passa a ser criado no provisionamento (init-roles.sh), pronto
  para receber, em PR futuro, funções SECURITY DEFINER - a transferência de dono exige
  privilégios de superusuário indisponíveis ao papel de migração.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
dependencies: str | Sequence[str] | None = None

LOOKUP_ROLE = "rentaldesk_lookup"
ROUTE_LOOKUP_GUC = "app.route_lookup_key"


def _politica_rota_sem_wildcard() -> None:
    op.execute("DROP POLICY IF EXISTS route_read ON public.tenant_route")
    op.execute(
        """
CREATE POLICY route_read ON public.tenant_route FOR SELECT
USING ((tenant_id = public.app_current_tenant())
       OR (concat_ws('|', channel, external_id)
           = current_setting('app.route_lookup_key', true)));
        """
    )


def _gatilhos_apendice_somente() -> None:
    # Cada tabela recebe dois gatilhos: mutação de linha (UPDATE/DELETE) e TRUNCATE,
    # ambos chamando reject_change() - mesmo padrão do audit_log (auditoria anterior).
    op.execute(
        """
DROP TRIGGER IF EXISTS decision_ledger_immutable ON public.decision_ledger;
CREATE TRIGGER decision_ledger_immutable
    BEFORE DELETE OR UPDATE ON public.decision_ledger
    FOR EACH ROW EXECUTE FUNCTION public.reject_change();
DROP TRIGGER IF EXISTS decision_ledger_no_truncate ON public.decision_ledger;
CREATE TRIGGER decision_ledger_no_truncate
    BEFORE TRUNCATE ON public.decision_ledger
    FOR EACH STATEMENT EXECUTE FUNCTION public.reject_change();
        """
    )
    op.execute(
        """
DROP TRIGGER IF EXISTS cost_events_immutable ON public.cost_events;
CREATE TRIGGER cost_events_immutable
    BEFORE DELETE OR UPDATE ON public.cost_events
    FOR EACH ROW EXECUTE FUNCTION public.reject_change();
DROP TRIGGER IF EXISTS cost_events_no_truncate ON public.cost_events;
CREATE TRIGGER cost_events_no_truncate
    BEFORE TRUNCATE ON public.cost_events
    FOR EACH STATEMENT EXECUTE FUNCTION public.reject_change();
        """
    )
    op.execute(
        """
DROP TRIGGER IF EXISTS atribuicao_eventos_immutable ON public.atribuicao_eventos;
CREATE TRIGGER atribuicao_eventos_immutable
    BEFORE DELETE OR UPDATE ON public.atribuicao_eventos
    FOR EACH ROW EXECUTE FUNCTION public.reject_change();
DROP TRIGGER IF EXISTS atribuicao_eventos_no_truncate ON public.atribuicao_eventos;
CREATE TRIGGER atribuicao_eventos_no_truncate
    BEFORE TRUNCATE ON public.atribuicao_eventos
    FOR EACH STATEMENT EXECUTE FUNCTION public.reject_change();
        """
    )
    op.execute(
        """
DROP TRIGGER IF EXISTS qr_telemetry_events_immutable ON public.qr_telemetry_events;
CREATE TRIGGER qr_telemetry_events_immutable
    BEFORE DELETE OR UPDATE ON public.qr_telemetry_events
    FOR EACH ROW EXECUTE FUNCTION public.reject_change();
DROP TRIGGER IF EXISTS qr_telemetry_events_no_truncate ON public.qr_telemetry_events;
CREATE TRIGGER qr_telemetry_events_no_truncate
    BEFORE TRUNCATE ON public.qr_telemetry_events
    FOR EACH STATEMENT EXECUTE FUNCTION public.reject_change();
        """
    )
    op.execute(
        """
DROP TRIGGER IF EXISTS sync_runs_immutable ON public.sync_runs;
CREATE TRIGGER sync_runs_immutable
    BEFORE DELETE OR UPDATE ON public.sync_runs
    FOR EACH ROW EXECUTE FUNCTION public.reject_change();
DROP TRIGGER IF EXISTS sync_runs_no_truncate ON public.sync_runs;
CREATE TRIGGER sync_runs_no_truncate
    BEFORE TRUNCATE ON public.sync_runs
    FOR EACH STATEMENT EXECUTE FUNCTION public.reject_change();
        """
    )


def _funcoes_resistentes() -> None:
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
CREATE OR REPLACE FUNCTION public.reject_change()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path = pg_catalog, public
AS $fn$
    BEGIN
        RAISE EXCEPTION '% é somente inclusão: % recusado', TG_TABLE_NAME, TG_OP
            USING ERRCODE = '42501';
    END;
$fn$;
        """
    )


def _privilegios_minimos() -> None:
    # Papel de leitura estreita: somente COLUNAS específicas das duas tabelas globais;
    # zero escrita em qualquer tabela (nenhum INSERT/UPDATE/DELETE/TRUNCATE concedido).
    op.execute(
        """
GRANT USAGE ON SCHEMA public TO rentaldesk_lookup;
GRANT SELECT (channel, external_id, tenant_id)
    ON public.tenant_route TO rentaldesk_lookup;
GRANT SELECT (id, email, password_hash, totp_secret_enc, is_operator, is_active,
              failed_logins, locked_until, last_login_at, created_at, updated_at)
    ON public.app_user TO rentaldesk_lookup;
REVOKE DELETE ON public.app_user FROM rentaldesk_app;
        """
    )


def upgrade() -> None:
    _politica_rota_sem_wildcard()
    _gatilhos_apendice_somente()
    _funcoes_resistentes()
    _privilegios_minimos()


def downgrade() -> None:
    op.execute(
        """
CREATE OR REPLACE FUNCTION public.app_current_tenant()
 RETURNS uuid
 LANGUAGE sql
 STABLE PARALLEL SAFE
AS $fn$
    SELECT NULLIF(current_setting('app.current_tenant_id', true), '')::uuid;
$fn$;
CREATE OR REPLACE FUNCTION public.app_current_user()
 RETURNS uuid
 LANGUAGE sql
 STABLE PARALLEL SAFE
AS $fn$
    SELECT NULLIF(current_setting('app.current_user_id', true), '')::uuid;
$fn$;
CREATE OR REPLACE FUNCTION public.reject_change()
 RETURNS trigger
 LANGUAGE plpgsql
AS $fn$
    BEGIN
        RAISE EXCEPTION '% é somente inclusão: % recusado', TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'insufficient_privilege';
    END;
$fn$;
        """
    )
    op.execute(
        """
DROP TRIGGER IF EXISTS decision_ledger_no_truncate ON public.decision_ledger;
DROP TRIGGER IF EXISTS decision_ledger_immutable ON public.decision_ledger;
DROP TRIGGER IF EXISTS cost_events_no_truncate ON public.cost_events;
DROP TRIGGER IF EXISTS cost_events_immutable ON public.cost_events;
DROP TRIGGER IF EXISTS atribuicao_eventos_no_truncate ON public.atribuicao_eventos;
DROP TRIGGER IF EXISTS atribuicao_eventos_immutable ON public.atribuicao_eventos;
DROP TRIGGER IF EXISTS qr_telemetry_events_no_truncate ON public.qr_telemetry_events;
DROP TRIGGER IF EXISTS qr_telemetry_events_immutable ON public.qr_telemetry_events;
DROP TRIGGER IF EXISTS sync_runs_no_truncate ON public.sync_runs;
DROP TRIGGER IF EXISTS sync_runs_immutable ON public.sync_runs;
        """
    )
    op.execute(
        """
DROP POLICY IF EXISTS route_read ON public.tenant_route;
CREATE POLICY route_read ON public.tenant_route FOR SELECT
    USING (true);
        """
    )
    # Rollback simétrico: devolve a capacidade anterior de DELETE físico à aplicação.
    op.execute("GRANT DELETE ON public.app_user TO rentaldesk_app")
    # O papel rentaldesk_lookup fica intacto de propósito: removê-lo quebraria bancos
    # compartilhados que já o tenham; seus grants residuais são inertes sem funções.
