#!/bin/bash
# Tự kiểm CP3 (5 mục của guides/PHASES.md). Chạy từ gốc repo: bash services/pipeline/selfcheck.sh 2>&1 | tee evidence/cp3-pipeline.txt
# Không hardcode ID: khách chọn bằng SQL lúc chạy. Không in bí mật.
set -u
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a
export MSYS_NO_PATHCONV=1
API=http://127.0.0.1:28116
H="Authorization: Bearer $PIPELINE_TOKEN"
pg() { docker exec vin-day28-postgres-1 psql -U postgres -d capstone -Atc "$1"; }
api() { curl -s -H "$H" "$API$1"; }
step() { curl -s -X POST -H "$H" -H 'content-type: application/json' -d '{"airflow_run_id":"selfcheck"}' "$API/steps/$1"; }
jget() { python -c "import sys,json; d=json.load(sys.stdin); print(d$1)"; }
gv() { api /publication | jget "['gold_version']"; }
wait_gv() { # chờ gold_version > $1 (tối đa 180 s)
  for i in $(seq 1 36); do v=$(gv); [ "$v" -gt "$1" ] 2>/dev/null && { echo "$v"; return; }; sleep 5; done; echo "$v"; }
AF=http://127.0.0.1:28102/api/v1
afapi() { curl -s -u "admin:$AIRFLOW_ADMIN_PASSWORD" "$AF$1"; }
recent_runs() { afapi "/dags/day28_data/dagRuns?order_by=-start_date&limit=${1:-5}" | python -c "import sys,json; print(' '.join(r['dag_run_id'] for r in json.load(sys.stdin)['dag_runs']))"; }
show_tasks() { afapi "/dags/day28_data/dagRuns/$1/taskInstances" | python -c "
import sys,json
for t in sorted(json.load(sys.stdin)['task_instances'], key=lambda t:t['start_date'] or ''): print('   ', t['task_id'], t['state'])"; }
want() { [ -z "${ONLY:-}" ] || [[ ",$ONLY," == *",$1,"* ]]; }
quar() { docker exec vin-day28-pipeline-1 python -c "from app import common as c; print(len(c.list_keys('quarantine/contract/')))"; }

echo "### CP3 tự kiểm $(date -u +%FT%TZ)"
echo "--- pipeline /tables"; api /tables
echo; echo "--- publication ban đầu"; api /publication; echo

if want 1; then
echo; echo "$(date -u +%FT%TZ) ===== 1. Sửa nguồn -> gold_version tăng, /facts đổi ====="
ACC=$(pg "select id from crm.accounts where status='active' and segment='mid' order by random() limit 1")
OLD=$(pg "select credit_vnd from crm.accounts where id='$ACC'")
NEW=$((OLD + 10000000)); [ $NEW -gt 2000000000 ] && NEW=$((OLD - 10000000))
V0=$(gv); echo "khách=$ACC credit cũ=$OLD -> mới=$NEW, gold_version trước=$V0"
echo "facts trước: $(api /facts/$ACC)"
pg "update crm.accounts set credit_vnd=$NEW where id='$ACC'" >/dev/null
V1=$(wait_gv $V0); echo "gold_version sau=$V1"
echo "facts sau:   $(api /facts/$ACC)"
echo "serving.account_features: $(pg "select account_id, credit_vnd, gold_version from serving.account_features where account_id='$ACC'")"
pg "update crm.accounts set credit_vnd=$OLD where id='$ACC'" >/dev/null; V1=$(wait_gv $V1); echo "đã khôi phục credit, gold_version=$V1"

fi
if want 2; then
echo; echo "$(date -u +%FT%TZ) ===== 2. credit_vnd vượt trần -> contract_check đỏ, Gold giữ nguyên, có quarantine ====="
ACC=$(pg "select id from crm.accounts where segment='sme' order by random() limit 1")
OLD=$(pg "select credit_vnd from crm.accounts where id='$ACC'")
VG=$(gv); Q0=$(quar); FACTS_BEFORE=$(api /facts/$ACC)
echo "khách sme=$ACC credit cũ=$OLD (trần sme 400.000.000); gold_version=$VG; số file quarantine/contract=$Q0"
pg "update crm.accounts set credit_vnd=999000000000 where id='$ACC'" >/dev/null
sleep 100
for rid in $(recent_runs 4); do
  out=$(show_tasks "$rid"); echo "$out" | grep -q 'contract_check failed' && { echo "run đỏ: $rid"; echo "$out"; break; }
done
echo "gold_version sau vi phạm=$(gv) (phải bằng $VG)"
echo "facts khách sau vi phạm (credit phải còn giá trị cũ): $(api /facts/$ACC)"
echo "số file quarantine/contract=$(quar)"
echo "bước contract trả (gọi tay): $(step contract | cut -c1-420)"
docker exec vin-day28-pipeline-1 python -c "
from app import common as c
k=sorted(c.list_keys('quarantine/contract/'))[-1]; d=c.get_json(k); print('quarantine mới nhất:',k); print(' failed:',d['failed'])"
echo "--- sửa lại nguồn"
pg "update crm.accounts set credit_vnd=$OLD where id='$ACC'" >/dev/null
sleep 80
for rid in $(recent_runs 4); do echo "run $rid"; show_tasks "$rid" | grep -E 'contract_check|silver_to_gold|publish'; done
echo "gold_version sau sửa=$(gv); facts: $(api /facts/$ACC)"

fi
if want 3; then
echo; echo "$(date -u +%FT%TZ) ===== 3. Xóa 1 khách -> biến mất khỏi Gold ====="
ACC=$(pg "select a.id from crm.accounts a join erp.orders o on o.account_id=a.id group by a.id order by random() limit 1")
V=$(gv); echo "khách=$ACC; facts trước: $(api /facts/$ACC | cut -c1-200)"
pg "delete from crm.accounts where id='$ACC'" >/dev/null
VN=$(wait_gv $V); echo "gold_version $V -> $VN"
echo "GET /facts/$ACC -> HTTP $(curl -s -o /dev/null -w '%{http_code}' -H "$H" $API/facts/$ACC)"
echo "serving.account_features còn dòng? $(pg "select count(*) from serving.account_features where account_id='$ACC'")"
echo "số khách Gold=$(api /tables | python -c "import sys,json; print([t['rows'] for t in json.load(sys.stdin)['tables'] if t['name']=='gold/account_facts'][0])") nguồn=$(pg 'select count(*) from crm.accounts')"

fi
if want 4; then
echo; echo "$(date -u +%FT%TZ) ===== 4. Chạy bronze 2 lần -> số dòng không đổi ====="
R0=$(api /tables | python -c "import sys,json; print([t['rows'] for t in json.load(sys.stdin)['tables'] if t['name']=='bronze/cdc'][0])")
echo "bronze/cdc rows trước=$R0"
step bronze | cut -c1-200; echo; step bronze | cut -c1-200; echo
R1=$(api /tables | python -c "import sys,json; print([t['rows'] for t in json.load(sys.stdin)['tables'] if t['name']=='bronze/cdc'][0])")
echo "bronze/cdc rows sau 2 lần=$R1 (bằng nhau: $([ "$R0" = "$R1" ] && echo CÓ || echo KHÔNG))"

fi
if want 5; then
echo; echo "$(date -u +%FT%TZ) ===== 5. Tìm kiếm ngữ nghĩa + lọc vai trò (embed qua LiteLLM, Qdrant) ====="
docker exec -i vin-day28-pipeline-1 python - <<'PY'
import httpx
from app import common as c
def search(q, allowed):
    v = httpx.post(f"{c.LITELLM_URL}/v1/embeddings", headers={"Authorization": f"Bearer {c.LITELLM_KEY}"},
                   json={"model": "embed", "input": [q]}, timeout=60).json()["data"][0]["embedding"]
    r = httpx.post(f"{c.QDRANT_URL}/collections/docs/points/search", headers={"api-key": c.QDRANT_KEY}, timeout=60,
                   json={"vector": v, "limit": 3, "with_payload": ["doc_id", "title", "category", "min_role"],
                         "filter": {"must": [{"key": "min_role", "match": {"any": allowed}}]}}).json()["result"]
    return len(v), [(h["payload"]["doc_id"], h["payload"]["category"], h["payload"]["min_role"], round(h["score"], 3), h["payload"]["title"]) for h in r]
q = "Ai được phê duyệt hạn mức tín dụng?"
for role, allowed in (("viewer", ["viewer"]), ("analyst", ["viewer", "analyst"]), ("admin", ["viewer", "analyst", "admin"])):
    dim, hits = search(q, allowed)
    print(f"[{role}] dim={dim}")
    for h in hits: print("   ", h)
cl = httpx.post(f"{c.QDRANT_URL}/collections/docs/points/count", headers={"api-key": c.QDRANT_KEY}, json={"exact": True}).json()
print("points:", cl["result"]["count"])
by = httpx.post(f"{c.QDRANT_URL}/collections/docs/points/scroll", headers={"api-key": c.QDRANT_KEY}, json={"limit": 100, "with_payload": ["min_role"]}).json()["result"]["points"]
from collections import Counter; print("min_role:", dict(Counter(p["payload"]["min_role"] for p in by)))
PY
fi
if want 6; then
echo; echo "$(date -u +%FT%TZ) ===== 6. Gold không kẹt khi bước sau lỗi hạ tầng (bronze đã đọc, Gold cũ, restart pipeline) ====="
ACC=$(pg "select id from crm.accounts where status='active' and segment='mid' order by random() limit 1")
OLD=$(pg "select credit_vnd from crm.accounts where id='$ACC'"); NEW=$((OLD + 10000000)); [ $NEW -gt 2000000000 ] && NEW=$((OLD - 10000000))
V0=$(gv); echo "khách=$ACC $OLD -> $NEW; gold_version=$V0"
docker stop vin-day28-airflow-scheduler-1 >/dev/null
pg "update crm.accounts set credit_vnd=$NEW where id='$ACC'" >/dev/null; sleep 8
echo "chạy tay bronze+silver rồi dừng (mô phỏng lỗi sau bronze): $(step bronze | cut -c1-120) | $(step silver | cut -c1-100)"
docker restart vin-day28-pipeline-1 >/dev/null; sleep 12
echo "sau restart pipeline: gold_version=$(gv) (Gold còn cũ), bronze tiếp theo báo: $(step bronze | cut -c1-160)"
docker start vin-day28-airflow-scheduler-1 >/dev/null
V1=$(wait_gv $V0); echo "bật lại scheduler -> gold_version=$V1"; echo "facts: $(api /facts/$ACC)"
pg "update crm.accounts set credit_vnd=$OLD where id='$ACC'" >/dev/null; wait_gv $V1 >/dev/null; echo "đã khôi phục credit"
fi
echo; echo "--- metrics"; curl -s $API/metrics | grep -E '^day28_pipeline_(steps_total\{step="(bronze|publish|contract)"|gold_version|published_seconds|cdc_delay|bronze_heartbeat)' | head -14
echo; echo "--- lineage (3 mới nhất)"; api "/lineage/events?limit=3" | python -c "import sys,json; [print(e['eventType'],e['job']['name'],e['eventTime'],e.get('rowCount')) for e in json.load(sys.stdin)['events']]"
