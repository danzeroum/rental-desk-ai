#!/usr/bin/env bash
# Atualiza APP_GIT_SHA no arquivo .env com o commit atual (mantem os demais valores).
set -euo pipefail
ENV_FILE="${1:-.env}"
sha="$(git rev-parse --short HEAD)"
if grep -q "^APP_GIT_SHA=" "$ENV_FILE" 2>/dev/null; then
  sed -i "s/^APP_GIT_SHA=.*/APP_GIT_SHA=${sha}/" "$ENV_FILE"
else
  printf "APP_GIT_SHA=%s\\n" "${sha}" >> "$ENV_FILE"
fi
echo "APP_GIT_SHA=${sha} registrada em ${ENV_FILE}"
