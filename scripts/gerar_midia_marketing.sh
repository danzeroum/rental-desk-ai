#!/usr/bin/env bash
# Mídia da landing (`make marketing-media`): o produto real, numa imobiliária 100% fictícia.
#
# Sobe um ambiente DESCARTÁVEL e grava os prints e o vídeo de marketing/site/assets/<pasta>:
#   - Postgres 16 novo (initdb numa pasta temporária, porta livre, senhas aleatórias desta
#     execução) e Redis sem persistência, também em porta livre;
#   - migrações (alembic), seed fictício (scripts/marketing_demo_seed.py) e o app + worker de
#     verdade, com LLM_PROVIDER=fake (FakeLLM determinístico: nenhuma chamada paga), passando
#     pelo catálogo, pela busca e pelo validador reais;
#   - relógio congelado com libfaketime: Postgres, app, worker e seed leem a hora de um arquivo
#     que o roteiro reancora antes de cada cena (os horários na tela saem iguais a cada execução);
#   - o roteiro (scripts/gerar_midia_marketing.mjs) dirige o Chromium do Playwright e o ffmpeg.
# O `trap EXIT` derruba app, worker, Redis e Postgres e apaga a pasta temporária, com sucesso ou
# com falha; na falha, os logs ficam em /tmp/marketing-media-logs-<data>.
#
# Uso: make marketing-media   (ou: bash scripts/gerar_midia_marketing.sh [pasta-de-saida])
#      make marketing-dossie  (mesmo ambiente, outro roteiro: MM_DRIVER=scripts/gerar_dossie_exemplo.mjs
#                             e MM_SEM_VIDEO=1, que troca o ffmpeg por pdfinfo/pdftotext)
# Requer: Postgres 16 (initdb/pg_ctl), redis-server, libfaketime, ffmpeg com libx264 e libwebp,
# Node com Playwright e o venv do projeto (.venv, `make dev`).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
OUT="$(realpath -m "${1:-marketing/site/assets/demo-2026-12}")"
PY="${ROOT}/.venv/bin/python"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/marketing-media.XXXXXX")"
chmod 755 "${WORK}"
LOGS="${WORK}/logs"
mkdir -p "${LOGS}"
PGDATA_DIR="${WORK}/pg"
PIDS=()
PG_STARTED=false
REDIS_PORT=""

fail() { echo "ERRO: $*" >&2; exit 1; }

as_postgres() {
  # Como root, o cluster pertence ao usuário postgres (o initdb recusa rodar como root).
  if [[ "$(id -u)" -eq 0 ]]; then su postgres -s /bin/bash -c "$*"; else bash -c "$*"; fi
}

cleanup() {
  local code=$?
  set +e
  for pid in "${PIDS[@]}"; do kill "${pid}" 2>/dev/null; done
  for pid in "${PIDS[@]}"; do wait "${pid}" 2>/dev/null; done
  "${PG_STARTED}" && as_postgres "${PG_BIN}/pg_ctl -D ${PGDATA_DIR} -m immediate -w stop" \
    >/dev/null 2>&1
  if [[ "${code}" -ne 0 ]]; then
    local keep
    keep="/tmp/marketing-media-logs-$(date +%Y%m%dT%H%M%S)"
    mkdir -p "${keep}" && cp -r "${LOGS}/." "${keep}/" 2>/dev/null
    cp "${PGDATA_DIR}/log" "${keep}/postgres.log" 2>/dev/null
    echo "ERRO: geração falhou (saída ${code}); logs em ${keep}" >&2
  fi
  rm -rf "${WORK}"
  echo "ambiente descartável destruído (Postgres, Redis, app, worker e ${WORK})" >&2
  exit "${code}"
}
trap cleanup EXIT

# --- Ferramentas -----------------------------------------------------------------------
PG_BIN="${PG_BIN:-}"
if [[ -z "${PG_BIN}" ]]; then
  if [[ -x /usr/lib/postgresql/16/bin/pg_ctl ]]; then PG_BIN=/usr/lib/postgresql/16/bin
  elif command -v pg_ctl >/dev/null 2>&1; then PG_BIN="$(dirname "$(command -v pg_ctl)")"
  else fail "Postgres 16 não encontrado (initdb/pg_ctl)"; fi
fi
FAKETIME_LIB="${FAKETIME_LIB:-}"
for candidate in /usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1 \
  /usr/lib/aarch64-linux-gnu/faketime/libfaketimeMT.so.1 /usr/local/lib/faketime/libfaketimeMT.so.1; do
  [[ -z "${FAKETIME_LIB}" && -f "${candidate}" ]] && FAKETIME_LIB="${candidate}"
done
[[ -n "${FAKETIME_LIB}" ]] || fail "libfaketime não encontrada (apt install faketime)"
NO_VIDEO="${MM_SEM_VIDEO:-}"
tools=(redis-server redis-cli node)
if [[ "${NO_VIDEO}" == 1 ]]; then tools+=(pdfinfo pdftotext); else tools+=(ffmpeg ffprobe); fi
for tool in "${tools[@]}"; do
  command -v "${tool}" >/dev/null || fail "falta ${tool}"
done
[[ -x "${PY}" ]] || fail "venv do projeto ausente (${PY}); rode make dev"
node -e "require.resolve('playwright')" 2>/dev/null || fail "Node sem Playwright"
if [[ "${NO_VIDEO}" != 1 ]]; then
  encoders="$(ffmpeg -hide_banner -encoders 2>/dev/null)"
  [[ "${encoders}" == *libx264* && "${encoders}" == *libwebp* ]] || fail "ffmpeg sem libx264/libwebp"
fi

free_port() { "${PY}" -c "import socket; s=socket.socket(); s.bind(('127.0.0.1',0)); print(s.getsockname()[1])"; }
secret() { "${PY}" -c "import secrets; print(secrets.token_urlsafe(24))"; }

# --- Relógio congelado -------------------------------------------------------------------
# O roteiro reescreve este arquivo (deslocamento em segundos) antes de cada cena.
CLOCK_FILE="${WORK}/relogio"
EPOCH="2026-12-10T10:00:00-03:00"
epoch_s="$(date -d "${EPOCH}" +%s)"
echo "$(( epoch_s - $(date +%s) ))" > "${CLOCK_FILE}"
chmod 644 "${CLOCK_FILE}"
FAKE_ENV=(LD_PRELOAD="${FAKETIME_LIB}" FAKETIME_TIMESTAMP_FILE="${CLOCK_FILE}"
  FAKETIME_CACHE_DURATION=1 FAKETIME_DONT_FAKE_MONOTONIC=1 TZ=America/Sao_Paulo)
# O seed roda com o relógio PARADO (sem "@": o tempo não anda), para a planilha gerada, e com
# ela o código de conferência mostrado no painel, sair byte a byte igual a cada execução.
SEED_CLOCK="${WORK}/relogio-seed"
echo "2026-12-10 09:55:00" > "${SEED_CLOCK}"
chmod 644 "${SEED_CLOCK}"

# --- Postgres e Redis descartáveis ---------------------------------------------------------
PG_PORT="$(free_port)"
REDIS_PORT_CHOSEN="$(free_port)"
DB=rentaldesk
OWNER_PW="$(secret)"; APP_PW="$(secret)"; OPS_PW="$(secret)"
mkdir -p "${PGDATA_DIR}"
[[ "$(id -u)" -eq 0 ]] && chown postgres "${PGDATA_DIR}" "${WORK}"
echo "1/5 Postgres descartável na porta ${PG_PORT}"
as_postgres "${PG_BIN}/initdb -D ${PGDATA_DIR} -U postgres --auth-local=trust \
  --auth-host=scram-sha-256 --encoding=UTF8 --locale=C.UTF-8 >/dev/null"
as_postgres "env ${FAKE_ENV[*]} ${PG_BIN}/pg_ctl -D ${PGDATA_DIR} \
  -o '-p ${PG_PORT} -k ${WORK} -c listen_addresses=127.0.0.1' -l ${PGDATA_DIR}/log -w start" \
  >/dev/null
PG_STARTED=true
as_postgres "psql -h ${WORK} -p ${PG_PORT} -U postgres -X -q -c 'CREATE DATABASE ${DB}'"
as_postgres "PGHOST=${WORK} PGPORT=${PG_PORT} POSTGRES_USER=postgres POSTGRES_DB=${DB} \
  DB_OWNER_PASSWORD=${OWNER_PW} DB_APP_PASSWORD=${APP_PW} DB_OPS_PASSWORD=${OPS_PW} \
  bash ${ROOT}/deploy/postgres/init-roles.sh" >"${LOGS}/init-roles.log"
# Redis em primeiro plano, filho deste script (o trap o encerra e colhe; nada fica órfão).
redis-server --port "${REDIS_PORT_CHOSEN}" --bind 127.0.0.1 --save "" --appendonly no \
  --dir "${WORK}" --logfile "${LOGS}/redis.log" &
PIDS+=($!)
REDIS_PORT="${REDIS_PORT_CHOSEN}"
for _ in $(seq 1 50); do
  redis-cli -p "${REDIS_PORT}" ping >/dev/null 2>&1 && break
  sleep 0.1
done

PG="127.0.0.1:${PG_PORT}/${DB}"
APP_PORT="$(free_port)"
# Segredos só desta execução (o banco e o Redis somem no fim).
SECRET_KEY="$(secret)$(secret)"
DATA_ENCRYPTION_KEYS="k1:$("${PY}" -c 'import base64,os; print(base64.b64encode(os.urandom(32)).decode())')"
WHATSAPP_APP_SECRET="$(secret)"
WHATSAPP_VERIFY_TOKEN="$(secret)"
export SECRET_KEY DATA_ENCRYPTION_KEYS WHATSAPP_APP_SECRET WHATSAPP_VERIFY_TOKEN
export MARKETING_MEDIA_EPHEMERAL=1 ENV=development \
  DATABASE_URL="postgresql://rentaldesk_app:${APP_PW}@${PG}" \
  DATABASE_OPS_URL="postgresql://rentaldesk_ops:${OPS_PW}@${PG}" \
  DATABASE_MIGRATION_URL="postgresql://rentaldesk_owner:${OWNER_PW}@${PG}" \
  REDIS_URL="redis://127.0.0.1:${REDIS_PORT}/0" \
  LLM_PROVIDER=fake WHATSAPP_PROVIDER=fake TRANSCRIBER_PROVIDER=fake \
  DEBOUNCE_QUIET_SECONDS=1 DEBOUNCE_MAX_SECONDS=2 \
  PUBLIC_BASE_URL="https://assistente.example" MEDIA_STORAGE_DIR="${WORK}/media" \
  APP_GIT_SHA=marketing-media LOG_LEVEL=INFO

echo "2/5 migrações e seed fictício (Imobiliária Maré Alta · Litoral Norte)"
"${PY}" -m alembic upgrade head >"${LOGS}/alembic.log" 2>&1
env "${FAKE_ENV[@]}" FAKETIME_TIMESTAMP_FILE="${SEED_CLOCK}" "${PY}" scripts/marketing_demo_seed.py --saida "${WORK}/seed.json" base \
  >"${LOGS}/seed.log" 2>&1

echo "3/5 app e worker reais (FakeLLM) na porta ${APP_PORT}"
env "${FAKE_ENV[@]}" "${PY}" -m uvicorn app.main:create_app --factory --host 127.0.0.1 \
  --port "${APP_PORT}" >"${LOGS}/app.log" 2>&1 &
PIDS+=($!)
env "${FAKE_ENV[@]}" "${PY}" -m app.workers >"${LOGS}/worker.log" 2>&1 &
PIDS+=($!)
for _ in $(seq 1 60); do
  curl -fsS "http://127.0.0.1:${APP_PORT}/health" >/dev/null 2>&1 && break
  sleep 0.5
done
curl -fsS "http://127.0.0.1:${APP_PORT}/health" >/dev/null || fail "app não respondeu /health"

echo "4/5 roteiro ${MM_DRIVER:-scripts/gerar_midia_marketing.mjs} no Chromium"
mkdir -p "${OUT}"
MM_BASE_URL="http://localhost:${APP_PORT}" MM_SEED="${WORK}/seed.json" MM_WORK="${WORK}" \
  MM_OUT="${OUT}" MM_CLOCK_FILE="${CLOCK_FILE}" MM_PY="${PY}" \
  MM_FAKE_ENV="${FAKE_ENV[*]}" MM_SCRIPT="${MM_SCRIPT:-}" \
  node "${MM_DRIVER:-scripts/gerar_midia_marketing.mjs}" 2>&1 | tee "${LOGS}/roteiro.log"

echo "5/5 pronto: ${OUT}"
ls -l "${OUT}"
