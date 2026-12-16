#!/bin/sh
# Dang ky connector vin-postgres-cdc (idempotent: PUT /connectors/<ten>/config). Mat khau lay tu env, khong in ra.
set -eu
BODY=$(sed "s|__CDC_PASSWORD__|${CDC_PASSWORD}|" /config/vin-postgres-cdc.json)
i=0
until curl -fsS -o /dev/null http://connect:8083/connectors; do
  i=$((i+1)); [ "$i" -gt 60 ] && { echo "connect khong san sang"; exit 1; }
  sleep 3
done
code=$(curl -sS -o /tmp/resp.txt -w '%{http_code}' -X PUT -H 'Content-Type: application/json' \
  --data "$BODY" http://connect:8083/connectors/vin-postgres-cdc/config)
echo "PUT /connectors/vin-postgres-cdc/config -> HTTP $code"
case "$code" in 200|201) ;; *) sed "s|${CDC_PASSWORD}|***|g" /tmp/resp.txt; exit 1;; esac
sleep 5
curl -fsS http://connect:8083/connectors/vin-postgres-cdc/status; echo
