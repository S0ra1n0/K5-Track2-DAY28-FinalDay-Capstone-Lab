"""Đăng ký virtual key LiteLLM có ngân sách (idempotent). Chỉ dùng thư viện chuẩn.

Giá trị key lấy từ env (LITELLM_AGENT_KEY, LITELLM_RESEARCH_KEY) nên service nào cũng biết key của mình
mà không phải đọc kết quả của job. Key đã tồn tại -> bỏ qua. Không in giá trị key.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

URL = os.environ.get("LITELLM_URL", "http://litellm:4000").rstrip("/")
MASTER = os.environ["LITELLM_MASTER_KEY"]

# (biến env chứa key, alias, ngân sách USD, model cho phép)
KEYS = [
    ("LITELLM_AGENT_KEY", "agent-api", 1.0, ["llm", "embed"]),
    ("LITELLM_RESEARCH_KEY", "research-agent", 0.5, ["llm", "embed"]),
]


def call(path, body=None, token=None):
    req = urllib.request.Request(
        URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token or MASTER}", "Content-Type": "application/json"},
        method="GET" if body is None else "POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def main():
    for _ in range(30):  # chờ DB/prisma sẵn sàng
        try:
            if call("/health/liveliness")[0] == 200:
                break
        except OSError:
            pass
        time.sleep(2)
    rc = 0
    for env, alias, budget, models in KEYS:
        key = os.environ.get(env, "")
        if not key.startswith("sk-"):
            print(f"{alias}: thiếu hoặc sai định dạng {env} (cần sk-...)", file=sys.stderr)
            rc = 1
            continue
        # Không đưa key vào query string (lọt log LiteLLM): /key/info không tham số, xác thực bằng chính key đó
        st, _ = call("/key/info", token=key)
        if st == 200:
            print(f"{alias}: key đã tồn tại, bỏ qua")
            continue
        st, body = call(
            "/key/generate",
            {"key": key, "key_alias": alias, "max_budget": budget, "models": models,
             "metadata": {"service": alias}},
        )
        if st == 200:
            print(f"{alias}: đã tạo key, max_budget={budget} USD")
        else:
            print(f"{alias}: LỖI HTTP {st}: {str(body)[:200].replace(key, '***')}", file=sys.stderr)
            rc = 1
    sys.exit(rc)


main()
