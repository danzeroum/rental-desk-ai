#!/usr/bin/env bash
# Postgres 16 e Redis 7 de TESTE sem Docker (sandbox de agente, máquina sem Docker).
#
# Mesmas portas, banco e senhas de deploy/docker-compose.test.yml (que é o caminho com Docker:
# `make test-deps-up`). Idempotente: se já estiver de pé, só confere.
#
# Uso (na raiz do repositório):
#   bash scripts/test-deps-local.sh            # sobe/confere Postgres (55432) e Redis (56379)
#   bash scripts/test-deps-local.sh --reset    # banco de teste do zero + Redis de teste vazio
#
# Variáveis opcionais: TEST_PG_DATA (pasta do cluster; padrão /var/lib/postgresql/rental-desk-test),
# PG_BIN (pasta com initdb/pg_ctl; padrão: a do Postgres 16 instalado).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PG_PORT=55432
REDIS_PORT=56379
DB=rentaldesk_test
SOCKET_DIR=/tmp
DATA_DIR="${TEST_PG_DATA:-/var/lib/postgresql/rental-desk-test}"
PG_BIN="${PG_BIN:-}"
RESET=false
[[ "${1:-}" == "--reset" ]] && RESET=true

if [[ -z "${PG_BIN}" ]]; then
  if [[ -x /usr/lib/postgresql/16/bin/pg_ctl ]]; then
    PG_BIN=/usr/lib/postgresql/16/bin
  elif command -v pg_ctl >/dev/null 2>&1; then
    PG_BIN="$(dirname "$(command -v pg_ctl)")"
  else
    echo "ERRO: Postgres 16 não encontrado (instale postgresql-16 ou use make test-deps-up)" >&2
    exit 1
  fi
fi

as_postgres() {
  # O cluster pertence ao usuário postgres; como root, os comandos rodam como ele.
  if [[ "$(id -u)" -eq 0 ]]; then
    su postgres -c "$*"
  else
    bash -c "$*"
  fi
}

psql_admin() {
  as_postgres "psql -h ${SOCKET_DIR} -p ${PG_PORT} -U postgres -X -q -v ON_ERROR_STOP=1 $*"
}

if ! pg_isready -h localhost -p "${PG_PORT}" -q; then
  if [[ ! -f "${DATA_DIR}/PG_VERSION" ]]; then
    echo "Criando o cluster de teste em ${DATA_DIR}"
    mkdir -p "${DATA_DIR}"
    [[ "$(id -u)" -eq 0 ]] && chown postgres:postgres "${DATA_DIR}"
    as_postgres "${PG_BIN}/initdb -D ${DATA_DIR} -U postgres --auth-local=trust \
      --auth-host=scram-sha-256 --encoding=UTF8 --locale=C.UTF-8 >/dev/null"
  fi
  as_postgres "${PG_BIN}/pg_ctl -D ${DATA_DIR} -o '-p ${PG_PORT} -k ${SOCKET_DIR}' \
    -l ${DATA_DIR}/log -w start >/dev/null"
fi

# Mesma senha do superusuário do deploy/docker-compose.test.yml (POSTGRES_PASSWORD), só de
# teste: tests/system/test_backup_restore.py cria bancos com ela (TEST_DATABASE_ADMIN_URL).
psql_admin "-c \"ALTER ROLE postgres PASSWORD 'postgres'\""

if "${RESET}"; then
  psql_admin "-c 'DROP DATABASE IF EXISTS ${DB}'"
fi
if [[ "$(psql_admin "-tAc \"SELECT 1 FROM pg_database WHERE datname = '${DB}'\"")" != "1" ]]; then
  psql_admin "-c 'CREATE DATABASE ${DB}'"
fi
as_postgres "PGHOST=${SOCKET_DIR} PGPORT=${PG_PORT} POSTGRES_USER=postgres POSTGRES_DB=${DB} \
  DB_OWNER_PASSWORD=owner_pw DB_APP_PASSWORD=app_pw DB_OPS_PASSWORD=ops_pw \
  bash ${ROOT}/deploy/postgres/init-roles.sh >/dev/null"

if ! redis-cli -p "${REDIS_PORT}" ping >/dev/null 2>&1; then
  # Sem persistência: nada de dump.rdb na pasta do projeto.
  redis-server --port "${REDIS_PORT}" --daemonize yes --save "" --appendonly no \
    --dir "${SOCKET_DIR}" >/dev/null
fi
if "${RESET}"; then
  redis-cli -p "${REDIS_PORT}" -n 15 flushdb >/dev/null
fi

pg_isready -h localhost -p "${PG_PORT}"
echo "Redis: $(redis-cli -p "${REDIS_PORT}" ping)"
