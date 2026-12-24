#!/usr/bin/env bash
# Auditoria de isolamento entre imobiliárias (RLS) com o papel da aplicação (rentaldesk_app).
#
# Para cada imobiliária, abre transação com o contexto dela (SET LOCAL app.current_tenant_id)
# e confere perfil, imóveis aprovados, conversas, mensagens, passagens e canais; qualquer linha
# de outra imobiliária interrompe com FALHA e código de saída 1. Detalhes em
# scripts/check_isolation.sql.
#
# Arquitetura (revisão pós-CI): a lista de imobiliárias é obtida numa CONEXÃO ADMINISTRATIVA
# separada (papel com BYPASSRLS - rentaldesk_ops), pois sob FORCE ROW LEVEL SECURITY nem o dono
# enxerga linhas sem contexto; a verificação completa continua rodando como rentaldesk_app.
#
# Uso (na raiz do projeto, na VPS):
#   bash scripts/check_isolation.sh
# Contra outro banco (ex.: o de teste):
#   CHECK_DATABASE_URL=postgresql://rentaldesk_app:...@host/db \
#   CHECK_DATABASE_ADM_URL=postgresql://rentaldesk_ops:...@host/db bash scripts/check_isolation.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SQL="${ROOT}/scripts/check_isolation.sql"

lista_imobiliarias() {  # $1 = url administrativa (ops/postgres)
  psql "$1" -tA -c "select coalesce(string_agg(id::text, ',' order by id), '') from tenant"
}

rodar_auditoria() {  # $1 = url do papel da aplicação
  local app_url="$1"
  local adm_url="${CHECK_DATABASE_ADM_URL:-}"
  if [[ -z "${adm_url}" ]]; then
    echo "ERRO: defina CHECK_DATABASE_ADM_URL (conexão administrativa para enumerar as imobiliárias)." >&2
    exit 1
  fi
  local ids tmp
  ids="$(lista_imobiliarias "${adm_url}" | tr -d '[:space:]')"
  tmp="$(mktemp)"
  sed "s/__AGENCY_LIST__/${ids}/" "${SQL}" > "${tmp}"
  psql "${app_url}" -X -q -v ON_ERROR_STOP=1 -f "${tmp}"
  rm -f "${tmp}"
}

if [[ -n "${CHECK_DATABASE_URL:-}" ]]; then
  rodar_auditoria "${CHECK_DATABASE_URL}"
  exit 0
fi

cd "${ROOT}"
if [[ ! -f .env ]]; then
  echo "ERRO: .env não encontrado em ${ROOT}" >&2
  exit 1
fi
APP_PASSWORD="$(grep -E '^DB_APP_PASSWORD=' .env | head -n 1 | cut -d= -f2-)"
OPS_PASSWORD="$(grep -E '^DB_OPS_PASSWORD=' .env | head -n 1 | cut -d= -f2-)"
if [[ -z "${APP_PASSWORD}" || -z "${OPS_PASSWORD}" ]]; then
  echo "ERRO: DB_APP_PASSWORD e DB_OPS_PASSWORD devem constar no .env" >&2
  exit 1
fi

IDS="$(docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env \
  exec -T -e PGPASSWORD="${OPS_PASSWORD}" postgres \
  psql -h localhost -U rentaldesk_ops -d rentaldesk -tA -c "select coalesce(string_agg(id::text, ',' order by id), '') from tenant" | tr -d '[:space:]')"
TMP="$(mktemp)"
sed "s/__AGENCY_LIST__/${IDS}/" "${SQL}" > "${TMP}"
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env \
  exec -T -e PGPASSWORD="${APP_PASSWORD}" postgres \
  psql -h localhost -U rentaldesk_app -d rentaldesk -X -q -v ON_ERROR_STOP=1 -f - < "${TMP}"
rm -f "${TMP}"
