#!/bin/sh
# Tự kiểm CP1 (guides/PHASES.md). Không in giá trị bí mật: chỉ mã HTTP, số đếm, độ dài.
set -u
cd "$1"; TMPD="$2"
set -a; . ./.env; . ./.llm.env; set +a
L=http://127.0.0.1:28108
Q=http://127.0.0.1:28107
hr() { printf '\n== %s\n' "$1"; }
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }

echo "# evidence/cp1-core.txt · tự kiểm CP1 trên nhánh tích hợp"
echo "thời điểm: $(date '+%Y-%m-%d %H:%M:%S %z')"
echo "git: $(git rev-parse --short HEAD) ($(git branch --show-current))"

hr "make status"
docker compose ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Health}}\t{{.Ports}}'

hr "Postgres: pg_isready, extension vector, wal_level"
docker compose exec -T postgres pg_isready -U postgres
docker compose exec -T postgres psql -U postgres -d capstone -Atc "select 'extension: '||extname||' '||extversion from pg_extension where extname='vector'"
docker compose exec -T postgres psql -U postgres -Atc "show wal_level"
docker compose exec -T postgres psql -U postgres -Atc "select 'databases: '||string_agg(datname, ', ' order by datname) from pg_database where datname in ('capstone','airflow','litellm','langfuse','agent')"

hr "MinIO: health + bucket"
echo "health/live: $(code http://127.0.0.1:28103/minio/health/live)"
docker compose run --rm -T --entrypoint sh minio-init -c 'mc alias set m http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && mc ls m' 2>/dev/null | sed 's/^/  /'

hr "Qdrant: từ chối khi thiếu api-key"
echo "không api-key: $(code $Q/collections)"
echo "api-key sai:   $(code -H 'api-key: wrong-key' $Q/collections)"
echo "api-key đúng:  $(code -H "api-key: $QDRANT_API_KEY" $Q/collections)"

hr "LiteLLM: liveliness, key sai -> 401"
echo "/health/liveliness: $(code $L/health/liveliness)"
echo "chat với key sai:   $(code -X POST $L/v1/chat/completions -H 'Authorization: Bearer sk-wrong' -H 'Content-Type: application/json' -d '{"model":"llm","messages":[{"role":"user","content":"hi"}]}')"
echo "model alias (master key): $(curl -s $L/v1/models -H "Authorization: Bearer $LITELLM_MASTER_KEY" | python -c 'import sys,json; print(sorted(m["id"] for m in json.load(sys.stdin)["data"]))')"

hr "LiteLLM: một lệnh chat qua alias llm (virtual key agent-api, max_tokens 30)"
printf '%s' '{"model":"llm","max_tokens":30,"messages":[{"role":"user","content":"Trả lời đúng một từ: Xin chào bằng tiếng Anh là gì?"}]}' > "$TMPD/cp1-chat.json"
curl -s $L/v1/chat/completions -H "Authorization: Bearer $LITELLM_AGENT_KEY" -H 'Content-Type: application/json' --data-binary @"$TMPD/cp1-chat.json" \
  | python -c 'import sys,json; r=json.load(sys.stdin); print("model:", r.get("model")); print("answer:", r["choices"][0]["message"]["content"].strip()); print("usage:", r.get("usage",{}).get("prompt_tokens"), "in /", r.get("usage",{}).get("completion_tokens"), "out")'

hr "LiteLLM: POST /v1/embeddings model embed -> 384 chiều"
printf '%s' '{"model":"embed","input":["Ai được phê duyệt hạn mức tín dụng?","Điều kiện nâng hạn mức"]}' > "$TMPD/cp1-emb.json"
curl -s $L/v1/embeddings -H "Authorization: Bearer $LITELLM_AGENT_KEY" -H 'Content-Type: application/json' --data-binary @"$TMPD/cp1-emb.json" \
  | python -c 'import sys,json; r=json.load(sys.stdin); print("vectors:", len(r["data"]), "| dims:", [len(d["embedding"]) for d in r["data"]], "| model:", r.get("model"))'
rm -f "$TMPD/cp1-chat.json" "$TMPD/cp1-emb.json"

hr "LiteLLM: spend của virtual key (ghi theo lô, chờ 75 s)"
sleep 75
for k in AGENT RESEARCH; do
  eval v=\$LITELLM_${k}_KEY
  curl -s $L/key/info -H "Authorization: Bearer $v" | python -c 'import sys,json; i=json.load(sys.stdin)["info"]; print(i.get("key_alias"), "| max_budget:", i.get("max_budget"), "| spend:", i.get("spend"))'
done

hr "LiteLLM: /metrics/ (có dấu /)"
echo "/metrics  (không /): $(code $L/metrics)"
echo "/metrics/ : $(code $L/metrics/) | số dòng litellm_*: $(curl -s $L/metrics/ | grep -c '^litellm_')"

hr "Cổng chỉ bind 127.0.0.1 + mem_limit"
docker ps --filter label=com.docker.compose.project=vin-day28 --format '{{.Names}}\t{{.Ports}}'
for c in $(docker ps -q --filter label=com.docker.compose.project=vin-day28); do
  docker inspect -f '{{.Name}} mem_limit={{.HostConfig.Memory}}' "$c"
done
