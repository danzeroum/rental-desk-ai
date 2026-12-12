#!/usr/bin/env bash
# Smoke ponta a ponta do app móvel contra o backend real (D098).
#
# Sobe a API local (uvicorn) apontando para o Postgres/Redis de TESTE, cria uma imobiliária com
# gestor, corretor e uma passagem (scripts/app_smoke.py) e roda o teste Flutter
# mobile/test/e2e/real_api_smoke_test.dart com o HttpAppApi de verdade:
#   login 3 etapas → passagens → assumir → enviar com client_id → imagem (D101) → evento SSE →
#   gestor encerra a sessão → bloqueio imediato.
#
# Pré-requisitos: bash scripts/test-deps-local.sh (Postgres e Redis de teste), uv e flutter.
# Uso:
#   bash scripts/app-smoke.sh            roda o smoke (porta 8765; SMOKE_PORT=... para trocar)
#   bash scripts/app-smoke.sh --servir   só sobe a API em http://localhost:8000 com os dados e
#                                        fica no ar para `flutter run --dart-define=API_BASE_URL=...`
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
serve=false
[[ "${1:-}" == "--servir" ]] && serve=true
if "${serve}"; then port="${SMOKE_PORT:-8000}"; else port="${SMOKE_PORT:-8765}"; fi
work="$(mktemp -d)"
cleanup() {
  if [[ -n "${server_pid:-}" ]]; then
    pkill -P "${server_pid}" 2>/dev/null || true
    kill "${server_pid}" 2>/dev/null || true
  fi
  rm -rf "${work}"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# Só banco e Redis de teste (nunca o .env de produção). Segredos fixos e locais.
export ENV=development
export SECRET_KEY="smoke-local-${port}-ssssssssssssssssssssssssssssssssssssssss"
export DATA_ENCRYPTION_KEYS="${TEST_ENCRYPTION_KEYS:-k1:QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=}"
export DATABASE_URL="${TEST_DATABASE_URL:-postgresql://rentaldesk_app:app_pw@localhost:55432/rentaldesk_test}"
export DATABASE_OPS_URL="${TEST_DATABASE_OPS_URL:-postgresql://rentaldesk_ops:ops_pw@localhost:55432/rentaldesk_test}"
export DATABASE_MIGRATION_URL="${TEST_DATABASE_MIGRATION_URL:-postgresql://rentaldesk_owner:owner_pw@localhost:55432/rentaldesk_test}"
export REDIS_URL="${TEST_REDIS_URL_SMOKE:-redis://localhost:56379/14}"
export MEDIA_STORAGE_DIR="${work}/media" # imagens do chat (D101): somem com o diretório temporário

cd "${root}"
echo "== migrações (banco de teste)"
uv run alembic upgrade head

echo "== API local em http://localhost:${port}"
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port "${port}" \
  > "${work}/api.log" 2>&1 &
server_pid=$!
for _ in $(seq 1 60); do
  curl -fsS "http://127.0.0.1:${port}/health/live" > /dev/null 2>&1 && break
  sleep 0.5
done
if ! curl -fsS "http://127.0.0.1:${port}/health/live" > /dev/null; then
  echo "ERRO: a API não subiu. Log:" >&2
  cat "${work}/api.log" >&2
  exit 1
fi

echo "== dados do smoke"
uv run python -m scripts.app_smoke > "${work}/seed.json"

if "${serve}"; then
  echo
  echo "API no ar. No app (debug): flutter run --dart-define=API_BASE_URL=http://localhost:${port}"
  echo "(emulador Android: http://10.0.2.2:${port}). Pessoas criadas (senha e segredo TOTP):"
  uv run python - "${work}/seed.json" <<'PY'
import json, sys
seed = json.load(open(sys.argv[1]))
for role in ("gestor", "corretor"):
    p = seed[role]
    print(f"  {role}: {p['email']} · senha: {p['password']} · TOTP: {p['totp_secret']}")
PY
  echo "Código do autenticador agora: uv run python -c \"from datetime import UTC, datetime;" \
    "from app.core.security import totp_code; print(totp_code('<SEGREDO>', datetime.now(UTC)))\""
  echo "Ctrl+C encerra."
  wait "${server_pid}"
  exit 0
fi

echo "== Flutter (HttpAppApi) contra a API real"
cd "${root}/mobile"
E2E_API_BASE_URL="http://localhost:${port}" E2E_SEED="${work}/seed.json" \
  flutter test test/e2e/real_api_smoke_test.dart --reporter expanded

echo "OK: smoke do app contra o backend real."
