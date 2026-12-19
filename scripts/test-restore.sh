#!/usr/bin/env bash
# Exercício de restauração isolado (D121): restaura um backup real num Postgres DESCARTÁVEL e
# confere migração, tabelas essenciais e a corrente do audit_log. Nunca toca o banco em uso.
#
#   make test-restore                    # último backup do volume `backups` (padrão: latest)
#   make test-restore FILE=remote        # último da cópia externa S3 (BACKUP_S3_* no .env)
#   make test-restore FILE=/caminho/rentaldesk-20261218T030000.dump.gpg   # arquivo no host
#
# Como é isolado:
# - rede Docker `--internal` própria (sem saída nem acesso à rede do compose);
# - Postgres 16 novo, sem volume nomeado, com senhas aleatórias desta execução;
# - o volume `backups` entra SOMENTE LEITURA;
# - usa o mesmo `restore-backup` (deploy/backup/restore.sh) e o mesmo `init-roles.sh` da VPS;
# - `trap EXIT` destrói contêiner, rede e volume temporário, com sucesso ou com falha.
#
# Saída 0: restaurou, `alembic current` = head, tabelas presentes e corrente íntegra.
# Imprime RPO observado (idade do backup) e RTO observado (tempo da restauração).
# O carimbo no nome do backup está no fuso do contêiner `backup` (TZ do compose,
# America/Sao_Paulo); BACKUP_TZ muda o fuso usado para ler o carimbo.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

ENV_FILE="${ENV_FILE:-.env}"
SOURCE="${FILE:-latest}"
RUN_ID="rd-test-restore-$$-$(date +%s)"
NET="${RUN_ID}-net"
PG="${RUN_ID}-pg"
SCRATCH="${RUN_ID}-dl"
DB="rentaldesk"
BACKUP_TZ="${BACKUP_TZ:-America/Sao_Paulo}"
ESSENTIAL_TABLES=(tenant tenant_member app_user conversation message audit_log data_snapshot
  property rate privacy_notice alembic_version)

fail() { echo "ERRO: $*" >&2; exit 1; }

# Idade do backup pelo carimbo do nome (<banco>-AAAAMMDDTHHMMSS.dump.gpg). O carimbo é a hora
# local do contêiner `backup` (BACKUP_TZ); lido como UTC, o RPO sairia 180 min maior.
rpo_of() {
  local stamp taken
  stamp="$(printf '%s' "$1" | sed -n 's/.*-\([0-9]\{8\}\)T\([0-9]\{2\}\)\([0-9]\{2\}\)\([0-9]\{2\}\)\.dump\.gpg$/\1 \2:\3:\4/p')"
  if [[ -z "${stamp}" ]]; then echo "indisponível"; return; fi
  if [[ ! -e "/usr/share/zoneinfo/${BACKUP_TZ}" ]]; then
    echo "indisponível (fuso ${BACKUP_TZ} ausente no host)"; return
  fi
  if ! taken="$(TZ="${BACKUP_TZ}" date -d "${stamp}" +%s 2>/dev/null)"; then
    echo "indisponível"; return
  fi
  echo "$(( ($(date +%s) - taken) / 60 )) min"
}

# Valor de uma chave no .env sem executar o arquivo (há valores com espaço e "<...>").
env_value() {
  local line
  line="$(grep -E "^$1=" "${ENV_FILE}" | tail -n 1 || true)"
  line="${line#*=}"
  line="${line%%[[:space:]]#*}"
  printf '%s' "${line}" | sed -e 's/[[:space:]]*$//'
}

random_secret() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 40; }

cleanup() {
  local code=$?
  docker rm -f -v "${PG}" >/dev/null 2>&1 || true
  docker network rm "${NET}" >/dev/null 2>&1 || true
  docker volume rm "${SCRATCH}" >/dev/null 2>&1 || true
  if [[ ${code} -eq 0 ]]; then
    echo "Ambiente descartável destruído (${RUN_ID})."
  else
    echo "FALHOU (código ${code}); ambiente descartável destruído (${RUN_ID})." >&2
  fi
}

command -v docker >/dev/null || fail "docker não encontrado"
[[ -f "${ENV_FILE}" ]] || fail "${ENV_FILE} não encontrado em ${ROOT}"
BACKUP_PASSPHRASE="$(env_value BACKUP_PASSPHRASE)"
[[ -n "${BACKUP_PASSPHRASE}" ]] || fail "BACKUP_PASSPHRASE vazio no ${ENV_FILE}"
export BACKUP_PASSPHRASE  # vai ao contêiner por `-e BACKUP_PASSPHRASE`, fora da linha de comando
IMAGE_NAME="$(env_value IMAGE_NAME)"; IMAGE_NAME="${IMAGE_NAME:-rental-desk-ai}"
APP_VERSION="$(env_value APP_VERSION)"; APP_VERSION="${APP_VERSION:-dev}"
APP_IMAGE="${IMAGE_NAME}:${APP_VERSION}"
BACKUP_IMAGE="${IMAGE_NAME}-backup:${APP_VERSION}"
BACKUP_VOLUME="${BACKUP_VOLUME:-rental-desk-ai_backups}"
for image in "${APP_IMAGE}" "${BACKUP_IMAGE}"; do
  docker image inspect "${image}" >/dev/null 2>&1 || fail "imagem ${image} ausente (rode make up)"
done

SUPER_PW="$(random_secret)"; OWNER_PW="$(random_secret)"
APP_PW="$(random_secret)"; OPS_PW="$(random_secret)"
trap cleanup EXIT

# Origem do backup: arquivo do host (bind somente leitura), volume `backups` ou cópia externa.
mounts=(); s3_env=(); target="${SOURCE}"
case "${SOURCE}" in
  latest) mounts=(-v "${BACKUP_VOLUME}:/backups:ro") ;;
  remote)
    docker volume create "${SCRATCH}" >/dev/null
    mounts=(-v "${SCRATCH}:/backups")
    for key in BACKUP_S3_BUCKET BACKUP_S3_ENDPOINT BACKUP_S3_REGION BACKUP_S3_PREFIX \
      BACKUP_S3_ACCESS_KEY BACKUP_S3_SECRET_KEY; do
      export "${key}=$(env_value "${key}")"
      s3_env+=(-e "${key}")  # herdado do ambiente: o valor não aparece no `ps`
    done ;;
  /*)
    [[ -f "${SOURCE}" ]] || fail "arquivo não encontrado: ${SOURCE}"
    mounts=(-v "$(dirname "${SOURCE}"):/host-backup:ro")
    target="/host-backup/$(basename "${SOURCE}")" ;;
  *) mounts=(-v "${BACKUP_VOLUME}:/backups:ro"); target="/backups/${SOURCE}" ;;
esac
if [[ "${SOURCE}" != remote && "${SOURCE}" != /* ]]; then
  docker volume inspect "${BACKUP_VOLUME}" >/dev/null 2>&1 \
    || fail "volume ${BACKUP_VOLUME} não existe (BACKUP_VOLUME=<nome> para outro)"
fi

echo "1/5 Postgres descartável ${PG} em rede interna ${NET}"
docker network create --internal "${NET}" >/dev/null
docker run -d --name "${PG}" --network "${NET}" \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD="${SUPER_PW}" -e POSTGRES_DB="${DB}" \
  -e DB_OWNER_PASSWORD="${OWNER_PW}" -e DB_APP_PASSWORD="${APP_PW}" -e DB_OPS_PASSWORD="${OPS_PW}" \
  -e POSTGRES_INITDB_ARGS="--locale=C.UTF-8 --encoding=UTF8" \
  -v "${ROOT}/deploy/postgres/init-roles.sh:/docker-entrypoint-initdb.d/10-init-roles.sh:ro" \
  postgres:16-alpine >/dev/null
# TCP só responde depois do init (o servidor temporário do initdb escuta só no socket).
for _ in $(seq 1 60); do
  docker exec "${PG}" pg_isready -q -h 127.0.0.1 -U postgres -d "${DB}" && break
  sleep 1
done
docker exec "${PG}" pg_isready -q -h 127.0.0.1 -U postgres -d "${DB}" || fail "Postgres não subiu"

echo "2/5 restore-backup ${SOURCE} (mesmo script da VPS, com --swap só no descartável)"
started="$(date +%s)"
restore_log="$(docker run --rm --network "${NET}" "${mounts[@]}" "${s3_env[@]}" \
  -e PGHOST="${PG}" -e PGUSER=postgres -e PGPASSWORD="${SUPER_PW}" -e PGDATABASE="${DB}" \
  -e BACKUP_PASSPHRASE "${BACKUP_IMAGE}" restore-backup "${target}" --swap)"
rto=$(( $(date +%s) - started ))
printf '%s\n' "${restore_log}"

pg_url() { printf 'postgresql://%s:%s@%s:5432/%s' "$1" "$2" "${PG}" "${DB}"; }
app_run() {
  docker run --rm --network "${NET}" \
    -e ENV=development -e LOG_LEVEL=WARNING -e SECRET_KEY="$(random_secret)" \
    -e DATA_ENCRYPTION_KEYS="k1:$(head -c 32 /dev/urandom | base64)" \
    -e REDIS_URL="redis://${RUN_ID}-sem-redis:6379/0" \
    -e DATABASE_URL="$(pg_url rentaldesk_app "${APP_PW}")" \
    -e DATABASE_OPS_URL="$(pg_url rentaldesk_ops "${OPS_PW}")" \
    -e DATABASE_MIGRATION_URL="$(pg_url rentaldesk_owner "${OWNER_PW}")" \
    "${APP_IMAGE}" "$@"
}

echo "3/5 alembic current = head"
current="$(app_run alembic current 2>/dev/null | awk '{print $1}' | tail -n 1)"
head_rev="$(app_run alembic heads 2>/dev/null | awk '{print $1}' | tail -n 1)"
echo "    current=${current:-?} head=${head_rev:-?}"
[[ -n "${current}" && "${current}" == "${head_rev}" ]] || fail "migração do backup fora do head"

echo "4/5 tabelas essenciais"
for table in "${ESSENTIAL_TABLES[@]}"; do
  found="$(docker exec "${PG}" psql -U postgres -d "${DB}" -Atc "SELECT to_regclass('public.${table}')")"
  [[ "${found}" == "${table}" ]] || fail "tabela ausente no backup: ${table}"
done
echo "    ${#ESSENTIAL_TABLES[@]} tabelas presentes"

echo "5/5 verify-audit-chain (todas as imobiliárias, papel de operações)"
app_run python -m app.cli verify-audit-chain --json

file="$(printf '%s\n' "${restore_log}" | sed -n 's/^Restaurando \([^ ]*\) em .*/\1/p' | head -n 1)"
echo "OK: backup ${file:-?} restaurado e conferido. RPO observado: $(rpo_of "${file}"). RTO observado: ${rto} s."
