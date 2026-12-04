#!/usr/bin/env bash
# Auditoria de isolamento entre imobiliárias (RLS) com o papel da aplicação (rentaldesk_app).
#
# Para cada imobiliária, abre transação com o contexto dela (SET LOCAL app.current_tenant_id)
# e confere perfil, imóveis aprovados, conversas, mensagens, passagens e canais; qualquer linha
# de outra imobiliária interrompe com FALHA e código de saída 1. Detalhes em
# scripts/check_isolation.sql.
#
# Uso (na raiz do projeto, na VPS):          bash scripts/check_isolation.sh
# Contra outro banco (ex.: o de teste):      CHECK_DATABASE_URL=postgresql://... bash scripts/check_isolation.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SQL="${ROOT}/scripts/check_isolation.sql"

if [[ -n "${CHECK_DATABASE_URL:-}" ]]; then
  exec psql "${CHECK_DATABASE_URL}" -X -q -v ON_ERROR_STOP=1 -f "${SQL}"
fi

cd "${ROOT}"
if [[ ! -f .env ]]; then
  echo "ERRO: .env não encontrado em ${ROOT}" >&2
  exit 1
fi
APP_PASSWORD="$(grep -E '^DB_APP_PASSWORD=' .env | head -n 1 | cut -d= -f2-)"
if [[ -z "${APP_PASSWORD}" ]]; then
  echo "ERRO: DB_APP_PASSWORD não está no .env" >&2
  exit 1
fi
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env \
  exec -T -e PGPASSWORD="${APP_PASSWORD}" postgres \
  psql -h localhost -U rentaldesk_app -d rentaldesk -X -q -v ON_ERROR_STOP=1 -f - < "${SQL}"
