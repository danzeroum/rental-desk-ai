#!/usr/bin/env sh
# Alerta 1 - saude externa (avisa so em transicao UP<->DOWN). Zero-PII.
# Rodar FORA da VPS monitorada (ver README.md). Config via ambiente/cofre.
set -eu
STATE_DIR="${HEALTH_STATE_DIR:-/var/lib/rentaldesk-healthcheck}"
URL="${HEALTH_URL:?configure HEALTH_URL apontando para GET /health}"
WEBHOOK="${HEALTH_WEBHOOK_URL:-}"
mkdir -p "$STATE_DIR"
st=$(curl -fsS -m 15 -o /dev/null -w '%{http_code}' "$URL" || echo 000)
now_state="UP"; [ "$st" != "200" ] && now_state="DOWN"
prev="DESCONHECIDO"
[ -f "$STATE_DIR/state" ] && prev=$(cat "$STATE_DIR/state")
if [ "$prev" != "$now_state" ]; then
  msg="$(date -u +%Y-%m-%dT%H:%M:%SZ) estado=$now_state http=$st"
  if [ -n "$WEBHOOK" ]; then
    printf '{\"texto\":\"%s\"}\n' "$msg" | curl -fsS -m 15 -X POST -H 'Content-Type: application/json' --data @- "$WEBHOOK" >/dev/null || :
  fi
  echo "$now_state" > "$STATE_DIR/state"
fi
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "$NOW tick estado=$now_state http=$st" >> "$STATE_DIR/history.log"
tail -n 200 "$STATE_DIR/history.log" > "$STATE_DIR/history.log.tmp" && mv "$STATE_DIR/history.log.tmp" "$STATE_DIR/history.log"
exit 0
