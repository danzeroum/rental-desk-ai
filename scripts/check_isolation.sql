-- Auditoria de isolamento entre imobiliárias (RLS), com o papel da aplicação.
--
-- Roda como `rentaldesk_app` (o mesmo papel do caminho de requisição, sem BYPASSRLS):
--   1. sem contexto de imobiliária, toda tabela com `tenant_id` devolve 0 linhas (fail-closed);
--   2. para cada imobiliária (enumeração via helper SECURITY DEFINER, revisão 0040), numa transação com
--      `set_config('app.current_tenant_id', <uuid>, true)` — o mesmo que `SET LOCAL` —, conta
--      as próprias linhas de cada tabela e confere que nenhuma linha de outra aparece;
--   3. mostra o resumo: perfil institucional, imóveis aprovados, conversas, mensagens, passagens
--      e canais.
-- Qualquer vazamento interrompe com ERRO (código de saída ≠ 0 no psql com ON_ERROR_STOP).
-- Uso na VPS: scripts/check_isolation.sh

\set ON_ERROR_STOP on
SET client_min_messages = notice;

DO $audit$
DECLARE
  bypass boolean;
  tbl text;
  aid uuid;
  label text;
  own bigint;
  foreign_rows bigint;
  visible_tenants bigint;
  tenants_checked int := 0;
  profile_fields text;
  approved bigint;
  conversations bigint;
  messages bigint;
  handoffs bigint;
  channels text;
  tables text[];
BEGIN
  SELECT rolbypassrls OR rolsuper INTO bypass FROM pg_roles WHERE rolname = current_user;
  IF bypass THEN
    RAISE EXCEPTION 'FALHA: o papel % ignora RLS; rode com rentaldesk_app', current_user;
  END IF;

  SELECT array_agg(c.relname::text ORDER BY c.relname) INTO tables
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped
   WHERE c.relkind = 'r' AND c.relname <> 'tenant_route'
     AND has_table_privilege(c.oid, 'SELECT');

  -- 1. Sem contexto: nada aparece (o banco falha fechado).
  PERFORM set_config('app.current_tenant_id', '', true);
  FOREACH tbl IN ARRAY tables LOOP
    EXECUTE format('SELECT count(*) FROM public.%I', tbl) INTO own;
    IF own > 0 THEN
      RAISE EXCEPTION 'FALHA: % mostra % linha(s) sem imobiliária no contexto', tbl, own;
    END IF;
  END LOOP;
  SELECT count(*) INTO visible_tenants FROM tenant;
  IF visible_tenants > 0 THEN
    RAISE EXCEPTION 'FALHA: tenant mostra % linha(s) sem contexto', visible_tenants;
  END IF;
  RAISE NOTICE 'OK sem contexto: % tabelas com tenant_id devolvem 0 linhas', array_length(tables, 1);

  -- 2. Cada imobiliária enxerga só o que é dela.
  -- Sob FORCE ROW LEVEL SECURITY nem o dono lista linhas sem contexto; por isso a lista de
  -- imobiliárias chega injetada pelo script invólucro (check_isolation.sh), obtida numa
  -- conexão administrativa à parte. O token abaixo vira um literal "id1,id2,..." ANTES da
  -- execução; toda a verificação roda como rentaldesk_app, tabela por tabela.
  FOREACH aid IN ARRAY (SELECT coalesce(string_to_array('__AGENCY_LIST__', ','), '{}')::uuid[])
  LOOP
    PERFORM set_config('app.current_tenant_id', aid::text, true);
    SELECT t.slug INTO label FROM tenant t;
    SELECT count(*) INTO visible_tenants FROM tenant;
    IF visible_tenants <> 1 OR NOT EXISTS (SELECT 1 FROM tenant t WHERE t.id = aid) THEN
      RAISE EXCEPTION 'FALHA: % enxerga % imobiliária(s)', label, visible_tenants;
    END IF;
    FOREACH tbl IN ARRAY tables LOOP
      EXECUTE format('SELECT count(*) FILTER (WHERE tenant_id = $1),
                             count(*) FILTER (WHERE tenant_id IS DISTINCT FROM $1)
                        FROM public.%I', tbl)
        INTO own, foreign_rows USING aid;
      IF foreign_rows > 0 THEN
        RAISE EXCEPTION 'FALHA: % enxerga % linha(s) de outra imobiliária em %',
          label, foreign_rows, tbl;
      END IF;
    END LOOP;

    SELECT coalesce(string_agg(k, ', ' ORDER BY k), 'vazio') INTO profile_fields
      FROM tenant, jsonb_object_keys(institutional_profile) AS k;
    SELECT count(*) INTO approved FROM property p JOIN tenant t ON p.snapshot_id = t.active_snapshot_id;
    SELECT count(*) INTO conversations FROM conversation;
    SELECT count(*) INTO messages FROM message;
    SELECT count(*) INTO handoffs FROM handoff;
    SELECT coalesce(string_agg(channel || CASE WHEN enabled THEN '' ELSE ' (desativado)' END,
                               ', ' ORDER BY channel), 'nenhum') INTO channels
      FROM tenant_channel;
    RAISE NOTICE 'OK %: perfil [%], imóveis aprovados %, conversas %, mensagens %, passagens %, canais [%]',
      label, profile_fields, approved, conversations, messages, handoffs, channels;
    tenants_checked := tenants_checked + 1;
  END LOOP;

  PERFORM set_config('app.current_tenant_id', '', true);
  RAISE NOTICE 'ISOLAMENTO OK: % imobiliária(s), % tabelas conferidas', tenants_checked,
    array_length(tables, 1);
END
$audit$;
