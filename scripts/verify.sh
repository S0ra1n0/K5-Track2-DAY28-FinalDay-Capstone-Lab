#!/bin/sh
# make verify: kiểm nhanh từng chặng CP1..CP6 (POSIX sh; cần curl + python3/python). Không in bí mật.
# Dùng: sh scripts/verify.sh [cp1 cp2 ... cp6]   (mặc định: cả 6 chặng). Thoát mã 1 nếu có mục FAIL.
set -u
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT" || exit 1

PY=$(command -v python3 || command -v python || true)
[ -n "$PY" ] || { echo "verify: cần python3" >&2; exit 2; }
command -v curl >/dev/null 2>&1 || { echo "verify: cần curl" >&2; exit 2; }

envget() { grep -E "^$1=" .env 2>/dev/null | head -n1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//'; }
QDRANT_API_KEY=$(envget QDRANT_API_KEY); LITELLM_MASTER_KEY=$(envget LITELLM_MASTER_KEY)
PIPELINE_TOKEN=$(envget PIPELINE_TOKEN); GRAFANA_ADMIN_PASSWORD=$(envget GRAFANA_ADMIN_PASSWORD)
LF_PK=$(envget LANGFUSE_PUBLIC_KEY); LF_SK=$(envget LANGFUSE_SECRET_KEY)
ANALYST_PASSWORD=$(envget ANALYST_PASSWORD); VIEWER_PASSWORD=$(envget VIEWER_PASSWORD)

PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); printf '[ OK ] %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf '[FAIL] %s%s\n' "$1" "${2:+  ($2)}"; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@" 2>/dev/null || echo 000; }
body() { curl -s --max-time 10 "$@" 2>/dev/null; }
expect() { # expect "mô tả" "mã mong" url [curl args...]
  d=$1; want=$2; shift 2; got=$(code "$@")
  if [ "$got" = "$want" ]; then ok "$d"; else bad "$d" "HTTP $got, mong $want"; fi
}
jq_() { "$PY" -c "import sys,json
try:
    d=json.load(sys.stdin)
    print($1)
except Exception as e:
    print('')" 2>/dev/null; }
svc_healthy() { # service
  s=$(docker compose ps -a --format '{{.Service}}|{{.State}}|{{.Health}}' 2>/dev/null | tr -d '\r' | grep "^$1|" | head -n1)
  case "$s" in *"|running|healthy"|*"|running|") ok "$1 running/healthy" ;; *) bad "$1 running/healthy" "${s:-không có container}" ;; esac
}
psql_() { docker compose exec -T postgres psql -U postgres -d "${2:-capstone}" -At -c "$1" 2>/dev/null | tr -d '\r'; }

cp1() {
  echo "--- CP1 · nền tảng, MinIO, Qdrant, LiteLLM"
  for s in postgres minio qdrant vllm-embedding litellm; do svc_healthy "$s"; done
  expect "MinIO /minio/health/live" 200 http://127.0.0.1:28103/minio/health/live
  expect "Qdrant không khóa -> 401" 401 http://127.0.0.1:28107/collections
  expect "Qdrant có khóa -> 200" 200 -H "api-key: $QDRANT_API_KEY" http://127.0.0.1:28107/collections
  expect "LiteLLM không khóa -> 401" 401 http://127.0.0.1:28108/v1/models
  expect "LiteLLM có khóa -> 200" 200 -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://127.0.0.1:28108/v1/models
  n=$(body -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://127.0.0.1:28108/v1/models | jq_ "' '.join(sorted(m['id'] for m in d['data']))")
  case " $n " in *" embed "*) case " $n " in *" llm "*) ok "LiteLLM có alias llm + embed" ;; *) bad "LiteLLM alias llm" "$n" ;; esac ;; *) bad "LiteLLM alias embed" "$n" ;; esac
}
cp2() {
  echo "--- CP2 · dữ liệu nguồn, Kafka, Debezium"
  n=$(psql_ "SELECT count(*) FROM crm.accounts")
  if [ "${n:-0}" -ge 200 ] 2>/dev/null; then ok "crm.accounts có $n dòng (>= 200)"; else bad "crm.accounts >= 200 dòng" "${n:-không đọc được}"; fi
  n=$(psql_ "SELECT count(*) FROM erp.orders"); if [ "${n:-0}" -ge 2000 ] 2>/dev/null; then ok "erp.orders có $n dòng (>= 2000)"; else bad "erp.orders >= 2000" "${n:-?}"; fi
  n=$(psql_ "SELECT count(*) FROM erp.credit_requests"); if [ "${n:-0}" -ge 300 ] 2>/dev/null; then ok "erp.credit_requests có $n dòng (>= 300)"; else bad "erp.credit_requests >= 300" "${n:-?}"; fi
  st=$(body http://127.0.0.1:28115/connectors/vin-postgres-cdc/status | jq_ "d['connector']['state']+'/'+','.join(t['state'] for t in d['tasks'])")
  case "$st" in RUNNING/RUNNING*) ok "connector vin-postgres-cdc $st" ;; *) bad "connector vin-postgres-cdc RUNNING" "${st:-không trả lời}" ;; esac
}
cp3() {
  echo "--- CP3 · pipeline, Gold, Qdrant docs"
  expect "pipeline /health" 200 http://127.0.0.1:28116/health
  gv=$(body -H "Authorization: Bearer $PIPELINE_TOKEN" http://127.0.0.1:28116/publication | jq_ "d['gold_version']")
  if [ -n "$gv" ] && [ "$gv" != "None" ]; then ok "pipeline /publication gold_version=$gv"; else bad "pipeline /publication có gold_version"; fi
  expect "pipeline không bearer -> 401/403" 401 http://127.0.0.1:28116/publication
  pts=$(body -H "api-key: $QDRANT_API_KEY" http://127.0.0.1:28107/collections/docs | jq_ "d['result']['points_count']")
  if [ "${pts:-0}" -ge 40 ] 2>/dev/null; then ok "Qdrant collection docs có $pts điểm (>= 40)"; else bad "Qdrant collection docs >= 40 điểm" "${pts:-không có}"; fi
}
cp4() {
  echo "--- CP4 · MCP, research-agent"
  expect "mcp-data /health" 200 http://127.0.0.1:28112/health
  expect "mcp-knowledge /health" 200 http://127.0.0.1:28113/health
  expect "mcp-actions /health" 200 http://127.0.0.1:28114/health
  expect "research-agent card công khai" 200 http://127.0.0.1:28111/.well-known/agent-card.json
  expect "mcp-data không JWT -> 401" 401 -X POST -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' http://127.0.0.1:28112/mcp
}
login_() { body -X POST -H 'Content-Type: application/json' -d "{\"username\":\"$1\",\"password\":\"$2\"}" http://127.0.0.1:28101/auth/login | jq_ "d['access_token']"; }
cp5() {
  echo "--- CP5 · agent-api, sandbox"
  expect "agent-api /health" 200 http://127.0.0.1:28101/health
  TA=$(login_ analyst "$ANALYST_PASSWORD"); TV=$(login_ viewer "$VIEWER_PASSWORD")
  if [ -n "$TA" ] && [ -n "$TV" ]; then ok "đăng nhập analyst + viewer"; else bad "đăng nhập analyst + viewer"; return; fi
  expect "analyst tools/call describe_dataset -> 200 (tools/list qua backend)" 200 -X POST -H "Authorization: Bearer $TA" -H 'Content-Type: application/json' -d '{"tool":"describe_dataset","args":{}}' http://127.0.0.1:28101/tools/call
  expect "viewer read_erp -> 403" 403 -X POST -H "Authorization: Bearer $TV" -H 'Content-Type: application/json' -d '{"tool":"read_erp","args":{"kind":"orders","limit":1}}' http://127.0.0.1:28101/tools/call
  expect "viewer /chat/resume -> 403" 403 -X POST -H "Authorization: Bearer $TV" -H 'Content-Type: application/json' -d '{"thread_id":"x","approve":true}' http://127.0.0.1:28101/chat/resume
  expect "agent-api không token -> 401" 401 -X POST -H 'Content-Type: application/json' -d '{"message":"x"}' http://127.0.0.1:28101/chat
  rt=$(body -H "Authorization: Bearer $TA" http://127.0.0.1:28101/sandbox/probe | jq_ "d['runtime']")
  if [ -n "$rt" ]; then ok "sandbox probe runtime=$rt"; else bad "sandbox /probe có runtime"; fi
}
cp6() {
  echo "--- CP6 · quan sát"
  for s in clickhouse redis langfuse-web langfuse-worker prometheus grafana; do svc_healthy "$s"; done
  expect "Prometheus /-/ready" 200 http://127.0.0.1:28106/-/ready
  up=$(body 'http://127.0.0.1:28106/api/v1/query?query=sum(up)' | jq_ "d['data']['result'][0]['value'][1]")
  tot=$(body 'http://127.0.0.1:28106/api/v1/query?query=count(up)' | jq_ "d['data']['result'][0]['value'][1]")
  if [ "$up" = "10" ] && [ "$tot" = "10" ]; then ok "Prometheus 10/10 target up"; else bad "Prometheus 10/10 target up" "up=${up:-?} tổng=${tot:-?}"; fi
  down=$(body http://127.0.0.1:28106/api/v1/targets | jq_ "','.join(t['labels']['job'] for t in d['data']['activeTargets'] if t['health']!='up')")
  [ -z "$down" ] || echo "       target không up: $down"
  rl=$(body http://127.0.0.1:28106/api/v1/rules | jq_ "' '.join(r['name'] for g in d['data']['groups'] for r in g['rules'] if r['type']=='alerting')")
  case "$rl" in *PipelineStalled*ScrapeDown*|*ScrapeDown*PipelineStalled*) ok "rule nạp: $rl" ;; *) bad "rule SLO nạp (PipelineStalled, ScrapeDown...)" "${rl:-không có}" ;; esac
  lt=$(body 'http://127.0.0.1:28106/api/v1/query?query=up%7Bjob%3D%22litellm%22%7D' | jq_ "d['data']['result'][0]['value'][1]")
  if [ "$lt" = "1" ]; then ok "LiteLLM là target up (/metrics/)"; else bad "LiteLLM target up" "${lt:-không có}"; fi
  expect "Grafana /api/health" 200 http://127.0.0.1:28105/api/health
  np=$(body -u "admin:$GRAFANA_ADMIN_PASSWORD" http://127.0.0.1:28105/api/dashboards/uid/day28-overview | jq_ "len(d['dashboard']['panels'])")
  if [ "${np:-0}" -ge 12 ] 2>/dev/null; then ok "Grafana dashboard day28-overview có $np panel (>= 12)"; else bad "Grafana dashboard >= 12 panel" "${np:-không có}"; fi
  ds=$(body -u "admin:$GRAFANA_ADMIN_PASSWORD" http://127.0.0.1:28105/api/datasources/uid/prometheus/health | jq_ "d['status']")
  if [ "$ds" = "OK" ]; then ok "Grafana datasource Prometheus OK"; else bad "Grafana datasource Prometheus" "${ds:-lỗi}"; fi
  expect "Langfuse /api/public/health" 200 http://127.0.0.1:28109/api/public/health
  expect "Langfuse khóa public/secret hợp lệ" 200 -u "$LF_PK:$LF_SK" 'http://127.0.0.1:28109/api/public/traces?limit=1'
  expect "Langfuse khóa sai -> 401" 401 -u "$LF_PK:sai" 'http://127.0.0.1:28109/api/public/traces?limit=1'
}

STAGES=${*:-cp1 cp2 cp3 cp4 cp5 cp6}
for s in $STAGES; do "$s"; done
echo "=== verify: $PASS đạt, $FAIL rớt"
[ "$FAIL" -eq 0 ]
