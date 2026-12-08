#!/usr/bin/env bash
# A verificação que todo agente roda antes de dar uma tarefa por pronta: a mesma sequência do CI
# (.github/workflows/ci.yml), na mesma ordem. Para no primeiro erro.
#
# Uso (na raiz do repositório):
#   bash scripts/verificar.sh            # completo: precisa de Postgres e Redis de teste
#   bash scripts/verificar.sh --rapido   # sem banco: lint, mapa, unidade e conjunto de ouro
#
# Postgres e Redis de teste: `make test-deps-up` (Docker) ou `bash scripts/test-deps-local.sh`.
# Como no CI, comece com o banco de teste limpo (`bash scripts/test-deps-local.sh --reset`): a ida e
# volta das migrações não é feita para um banco cheio de dados de rodadas anteriores.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
QUICK=false
[[ "${1:-}" == "--rapido" ]] && QUICK=true

step() { printf '\n==> %s\n' "$*"; }

step "ruff (lint)"
uv run ruff check .
step "ruff (formatação)"
uv run ruff format --check .
step "mypy"
uv run mypy
step "shellcheck"
make --no-print-directory shellcheck
step "mapa gerado do repositório em dia"
uv run python -m scripts.mapa_do_repositorio --check

if "${QUICK}"; then
  step "testes de unidade"
  uv run pytest tests/unit -q
  step "conjunto de ouro (FakeLLM)"
  uv run pytest tests/golden -q
  step "bateria E2E da lindo-imoveis-litoral (FakeLLM)"
  uv run pytest tests/e2e -q
  echo
  echo "OK (rápido). Antes de entregar, rode sem --rapido."
  exit 0
fi

step "migrações: ida, volta e ida (banco de teste)"
export DATABASE_MIGRATION_URL="${TEST_DATABASE_MIGRATION_URL:-postgresql://rentaldesk_owner:owner_pw@localhost:55432/rentaldesk_test}"
if ! { uv run alembic upgrade head && uv run alembic downgrade base && uv run alembic upgrade head; }; then
  echo "ERRO nas migrações. Como no CI, a ida e volta pressupõe banco de teste limpo:" >&2
  echo "  bash scripts/test-deps-local.sh --reset   (ou make test-deps-down test-deps-up)" >&2
  exit 1
fi
uv run alembic check
step "testes: unidade, integração e sistema (com cobertura)"
uv run pytest tests/unit tests/integration tests/system -q --cov --cov-report=term
step "cobertura dos módulos centrais (>= 90%)"
make --no-print-directory coverage-core
step "conjunto de ouro (FakeLLM)"
uv run pytest tests/golden -q
step "bateria E2E da lindo-imoveis-litoral (FakeLLM)"
uv run pytest tests/e2e -q
echo
echo "OK: tudo verde (mesma sequência do CI)."
