#!/bin/sh
# Tự kiểm CP6 (Observability). Chạy: sh evidence/scripts/cp6-check.sh 2>&1 | tee evidence/cp6-observability.txt
# Không in bí mật: khóa Langfuse/mật khẩu Grafana chỉ dùng làm tham số curl, không echo.
cd "$(dirname "$0")/../.." || exit 1
envget() { grep -E "^$1=" .env | head -n1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//'; }
LF_PK=$(envget LANGFUSE_PUBLIC_KEY); LF_SK=$(envget LANGFUSE_SECRET_KEY); GF=$(envget GRAFANA_ADMIN_PASSWORD)
PY=$(command -v python3 || command -v python)
P=http://127.0.0.1:28106
say() { printf '\n## %s\n' "$*"; }
say "thời điểm"; date '+%Y-%m-%d %H:%M:%S %Z'
say "container observability"
docker compose ps clickhouse redis langfuse-web langfuse-worker prometheus grafana --format 'table {{.Service}}\t{{.State}}\t{{.Health}}\t{{.Ports}}'
say "mem_limit / mức dùng RAM thực (docker stats)"
docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}' vin-day28-clickhouse-1 vin-day28-redis-1 vin-day28-langfuse-web-1 vin-day28-langfuse-worker-1 vin-day28-prometheus-1 vin-day28-grafana-1
say "Langfuse: /api/public/health"
curl -s http://127.0.0.1:28109/api/public/health; echo
say "Langfuse: khóa public/secret đúng -> HTTP; khóa sai -> HTTP"
curl -s -o /dev/null -w 'key dung (public+secret): HTTP %{http_code}\n' -u "$LF_PK:$LF_SK" 'http://127.0.0.1:28109/api/public/traces?limit=1'
curl -s -o /dev/null -w 'key sai: HTTP %{http_code}\n' -u "$LF_PK:sai" 'http://127.0.0.1:28109/api/public/traces?limit=1'
say "Langfuse: dự án khởi tạo từ env"
curl -s -u "$LF_PK:$LF_SK" http://127.0.0.1:28109/api/public/projects | "$PY" -c "import sys,json;d=json.load(sys.stdin);print([(p['id'],p['name']) for p in d['data']])"
say "Prometheus: target (job, health, lỗi)"
curl -s $P/api/v1/targets | "$PY" -c "
import sys,json
d=json.load(sys.stdin)['data']['activeTargets']
for t in sorted(d,key=lambda t:t['labels']['job']): print(f\"{t['labels']['job']:<16} {t['health']:<8} {t['scrapeUrl']}  {t['lastError'][:70]}{'  <- cho CP3 (pipeline chua co)' if t['labels']['job']=='pipeline' and t['health']!='up' else ''}\")
print('up:',sum(t['health']=='up' for t in d),'/',len(d))"
say "Prometheus: rule nạp"
curl -s $P/api/v1/rules | "$PY" -c "
import sys,json
for g in json.load(sys.stdin)['data']['groups']:
    for r in g['rules']: print(f\"{g['name']:<16} {r['type']:<9} {r['name']:<38} {r.get('state',''):<9} {r['health']}\")"
say "Prometheus: LiteLLM là target up (litellm_*)"
curl -s "$P/api/v1/query?query=up%7Bjob%3D%22litellm%22%7D" | "$PY" -c "import sys,json;print(json.load(sys.stdin)['data']['result'])"
curl -s "$P/api/v1/query?query=count%28%7B__name__%3D~%22litellm_.%2B%22%7D%29" | "$PY" -c "import sys,json;print('số series litellm_*:',json.load(sys.stdin)['data']['result'][0]['value'][1])"
say "Grafana: health, datasource, dashboard"
curl -s http://127.0.0.1:28105/api/health; echo
curl -s -u "admin:$GF" http://127.0.0.1:28105/api/datasources/uid/prometheus/health; echo
curl -s -u "admin:$GF" http://127.0.0.1:28105/api/dashboards/uid/day28-overview | "$PY" -c "
import sys,json
d=json.load(sys.stdin)['dashboard']
print(d['title'],'-',len(d['panels']),'panel')
for p in d['panels']: print(' -',p['title'])"
say "Grafana: panel có dữ liệu (truy vấn Prometheus qua datasource proxy)"
curl -s -u "admin:$GF" http://127.0.0.1:28105/api/dashboards/uid/day28-overview | "$PY" -c "
import sys,json,urllib.request,urllib.parse,subprocess
d=json.load(sys.stdin)['dashboard']
ok=0
for p in d['panels']:
    e=p['targets'][0]['expr']
    r=json.load(urllib.request.urlopen('http://127.0.0.1:28106/api/v1/query?query='+urllib.parse.quote(e)))
    n=len(r['data']['result']); ok+=n>0
    print(f\"{'có dữ liệu' if n else 'trống     '} ({n} series)  {p['title']}\")
print('panel có dữ liệu:',ok,'/',len(d['panels']))"
say "bộ test: dry-run"
$PY tests/acceptance/run.py --dry-run
