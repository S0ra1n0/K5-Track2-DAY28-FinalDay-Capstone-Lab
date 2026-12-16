"""Tự kiểm CP4 (chạy từ host, cần stack đang chạy và biến .env đã nạp). Không in token/khóa.

    set -a; . ./.env; set +a; python libs/authz/tests/e2e_cp4.py 2>&1 | tee evidence/cp4-mcp-a2a.txt
"""
import asyncio
import base64
import json
import os
import subprocess
import time
import urllib.request
import uuid

import jwt as pyjwt

import authz
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

E = os.environ
LITELLM = "http://127.0.0.1:28108"
DIRECT = {"data": "http://127.0.0.1:28112/mcp", "knowledge": "http://127.0.0.1:28113/mcp",
          "actions": "http://127.0.0.1:28114/mcp"}
FAILS = []


def check(name, ok, detail=""):
    print(f"  [{'OK ' if ok else 'LỖI'}] {name}" + (f" -> {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def head(t):
    print(f"\n== {t}")


def tok(role, ttl=120):
    return authz.issue("cp4-" + role, role, ttl)


def b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


async def call(url, headers, tool=None, args=None):
    async with streamablehttp_client(url, headers=headers) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            if tool is None:
                return [t.name for t in (await s.list_tools()).tools]
            res = await s.call_tool(tool, args or {})
            text = res.content[0].text if res.content else ""
            return res.isError, text, res.structuredContent


def direct(server, jwt_token):
    return DIRECT[server], {"Authorization": f"Bearer {jwt_token}"}


def via_litellm(jwt_token):
    h = {"Authorization": "Bearer " + E["LITELLM_AGENT_KEY"]}
    for s in DIRECT:
        h[f"x-mcp-{s}-authorization"] = f"Bearer {jwt_token}"
    return LITELLM + "/mcp", h


def pg(sql, admin=False):
    user, pw = ("postgres", E["PG_ADMIN_PASSWORD"]) if admin else ("agent_app", E["APP_DB_PASSWORD"])
    out = subprocess.run(["docker", "exec", "-e", f"PGPASSWORD={pw}", "vin-day28-postgres-1", "psql", "-h",
                          "127.0.0.1", "-U", user, "-d", "capstone", "-At", "-c", sql],
                         capture_output=True, text=True, timeout=30)
    return out.stdout.strip()


def http(method, url, body=None, headers=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


async def main():
    head("1. LiteLLM /mcp: tools/list thấy đủ 8 tool (tên dạng <server>-<tool>)")
    names = await call(*via_litellm(tok("analyst")))
    print("  ", sorted(names))
    check("đủ 8 tool", len(names) == 8)

    head("2. Phân quyền theo vai trò (viewer bị từ chối read_erp ở MCP trực tiếp VÀ qua LiteLLM)")
    r = await call(*direct("data", tok("viewer")), "read_erp", {"kind": "orders"})
    check("viewer -> read_erp (trực tiếp)", r[0] and r[1].startswith("FORBIDDEN:"), r[1])
    r = await call(*via_litellm(tok("viewer")), "data-read_erp", {"kind": "orders"})
    check("viewer -> read_erp (qua LiteLLM)", r[0] and "FORBIDDEN:" in r[1], r[1])
    r = await call(*direct("data", tok("analyst")), "read_erp", {"kind": "orders", "limit": 2})
    check("analyst -> read_erp", not r[0] and r[2]["count"] == 2, f"count={r[2] and r[2]['count']}")
    r = await call(*direct("data", tok("viewer")), "read_crm", {"limit": 1})
    check("viewer -> read_crm", not r[0] and r[2]["count"] == 1)
    r = await call(*direct("actions", tok("viewer")), "create_credit_request",
                   {"account_id": "x", "requested_vnd": 1, "reason": "r", "idempotency_key": "k" * 10})
    check("viewer -> create_credit_request", r[0] and r[1].startswith("FORBIDDEN:"), r[1])
    r = await call(*direct("data", tok("research")), "read_crm", {})
    check("research -> read_crm", r[0] and r[1].startswith("FORBIDDEN:"), r[1])
    r = await call(*direct("data", tok("viewer")), "query_gold", {"view": "region_summary"})
    print("   query_gold (pipeline có thể chưa chạy):", r[1][:120].replace("\n", " "))
    check("query_gold không crash, trả JSON hoặc UNAVAILABLE", r[0] is False or r[1].startswith("UNAVAILABLE:"))

    head("3. Token xấu bị từ chối (trực tiếp tới mcp-data)")
    now = int(time.time())
    bad = {
        "sai khóa ký": authz.issue("a", "admin", 60, secret="z" * 40),
        "hết hạn": pyjwt.encode({"iss": "vin-day28", "sub": "a", "role": "admin", "exp": now - 10},
                                E["JWT_SECRET"], "HS256"),
        "alg=none": f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'iss': 'vin-day28', 'sub': 'a', 'role': 'admin', 'exp': now + 99})}.",
        "sai iss": pyjwt.encode({"iss": "x", "sub": "a", "role": "admin", "exp": now + 99}, E["JWT_SECRET"], "HS256"),
        "role lạ": pyjwt.encode({"iss": "vin-day28", "sub": "a", "role": "root", "exp": now + 99},
                                E["JWT_SECRET"], "HS256"),
    }
    for label, t in bad.items():
        r = await call(*direct("data", t), "read_crm", {"limit": 1})
        check(label, r[0] and r[1].split(":")[0] in ("UNAUTHORIZED", "FORBIDDEN"), r[1])
    r = await call(DIRECT["data"], {}, "read_crm", {"limit": 1})
    check("không có header Authorization", r[0] and r[1].startswith("UNAUTHORIZED:"), r[1])

    head("4. create_credit_request idempotent + kiểm tham số")
    acct = pg("SELECT id FROM crm.accounts ORDER BY id LIMIT 1")
    key = f"cp4-selfcheck-{uuid.uuid4().hex[:12]}"
    args = {"account_id": acct, "requested_vnd": 1_000_000, "reason": "tự kiểm CP4", "idempotency_key": key}
    try:
        a = await call(*direct("actions", tok("analyst")), "create_credit_request", args)
        b = await call(*via_litellm(tok("analyst")), "actions-create_credit_request", args)
        print("   lần 1:", a[2])
        print("   lần 2 (qua LiteLLM):", b[2])
        rows = pg(f"SELECT count(*) FROM erp.credit_requests WHERE idempotency_key='{key}'")
        check("lần 1 created=true", a[2]["created"] is True and a[2]["idempotent_replay"] is False)
        check("lần 2 idempotent_replay=true, cùng request_id",
              b[2]["idempotent_replay"] is True and b[2]["request_id"] == a[2]["request_id"])
        check("đúng 1 dòng trong DB", rows == "1", rows)
        import hashlib
        want = "R-" + str(int(hashlib.sha256(key.encode()).hexdigest(), 16) % 100000000).zfill(8)
        check("request_id theo công thức CONTRACTS", a[2]["request_id"] == want)
        c = await call(*direct("actions", tok("analyst")), "create_credit_request", {**args, "requested_vnd": 2_000_000})
        check("cùng khóa khác nội dung -> CONFLICT", c[0] and c[1].startswith("CONFLICT:"), c[1])
        for label, patch in (("số tiền 0", {"requested_vnd": 0}), ("số tiền > 5 tỷ", {"requested_vnd": 5_000_000_001}),
                             ("khóa ngắn (<8)", {"idempotency_key": "short"}),
                             ("khách không tồn tại", {"account_id": "ZZ-NOPE-0"})):
            r = await call(*direct("actions", tok("analyst")), "create_credit_request", {**args, **patch, "idempotency_key": patch.get("idempotency_key", key + "-x")})
            check(label, r[0] and r[1].split(":")[0] in ("INVALID", "NOT_FOUND"), r[1])
        r = await call(*direct("actions", tok("analyst")), "create_credit_request",
                       {**args, "requested_vnd": 5_000_000_000, "idempotency_key": key + "-max"})
        check("đúng 5 tỷ được chấp nhận", not r[0], r[1][:80])
    finally:
        pg(f"DELETE FROM erp.credit_requests WHERE idempotency_key LIKE '{key}%'", admin=True)
        left = pg(f"SELECT count(*) FROM erp.credit_requests WHERE idempotency_key LIKE '{key}%'")
        print("   đã dọn dòng thử, còn lại:", left)

    head("5. search_documents / get_document (collection thử docs_gw_test, dựng rồi XÓA)")
    await knowledge_and_a2a()

    head("6. Agent card + A2A trên research-agent THẬT (cổng 28111)")
    await a2a_checks("http://127.0.0.1:28111", expect_completed=None)

    print("\nKẾT QUẢ:", "TẤT CẢ ĐẠT" if not FAILS else f"CÓ LỖI: {FAILS}")


def embed(texts):
    s, b = http("POST", LITELLM + "/v1/embeddings", {"model": "embed", "input": texts},
                {"Authorization": "Bearer " + E["LITELLM_KNOWLEDGE_KEY"]})
    assert s == 200, s
    return [d["embedding"] for d in b["data"]]


async def knowledge_and_a2a():
    qh = {"api-key": E["QDRANT_API_KEY"]}
    Q = "http://127.0.0.1:28107"
    docs = [
        ("DOC-TEST-01", "credit", "viewer", "Hạn mức tín dụng của khách SME tối đa 400 triệu đồng, vượt cần phê duyệt."),
        ("DOC-TEST-02", "credit", "analyst", "Quy trình nâng hạn mức: analyst lập yêu cầu, quản lý duyệt trong 2 ngày làm việc."),
        ("DOC-TEST-03", "ops", "admin", "Quy trình khẩn cấp khóa tài khoản: chỉ admin được phép thực hiện."),
    ]
    http("DELETE", Q + "/collections/docs_gw_test", headers=qh)
    http("PUT", Q + "/collections/docs_gw_test", {"vectors": {"size": 384, "distance": "Cosine"}}, qh)
    vecs = embed([d[3] for d in docs])
    pts = [{"id": str(uuid.uuid5(uuid.NAMESPACE_URL, d[0])), "vector": v,
            "payload": {"doc_id": d[0], "title": d[0], "category": d[1], "min_role": d[2], "content": d[3]}}
           for d, v in zip(docs, vecs)]
    http("PUT", Q + "/collections/docs_gw_test/points?wait=true", {"points": pts}, qh)
    env = {k: E[k] for k in ("JWT_SECRET", "QDRANT_API_KEY", "LITELLM_KNOWLEDGE_KEY", "LITELLM_RESEARCH_KEY", "A2A_TOKEN")}
    net = "vin-day28_agents-net"
    run = lambda *a: subprocess.run(["docker", *a], capture_output=True, text=True, env={**os.environ, **env})
    run("rm", "-f", "gw-test-knowledge", "gw-test-research")
    try:
        run("run", "-d", "--rm", "--name", "gw-test-knowledge", "--network", net, "--memory", "256m",
            "-e", "JWT_SECRET", "-e", "QDRANT_API_KEY", "-e", "LITELLM_KNOWLEDGE_KEY",
            "-e", "QDRANT_COLLECTION=docs_gw_test", "-p", "127.0.0.1:28193:8000", "vin-day28/mcp-knowledge:1")
        run("run", "-d", "--rm", "--name", "gw-test-research", "--network", net, "--memory", "256m",
            "-e", "JWT_SECRET", "-e", "A2A_TOKEN", "-e", "LITELLM_RESEARCH_KEY",
            "-e", "MCP_KNOWLEDGE_URL=http://gw-test-knowledge:8000/mcp", "-p", "127.0.0.1:28191:8000",
            "vin-day28/research-agent:1")
        time.sleep(8)
        kn = "http://127.0.0.1:28193/mcp"
        q = {"query": "hạn mức tín dụng và quy trình nâng hạn mức", "top_k": 5}
        for role, want in (("viewer", {"DOC-TEST-01"}), ("analyst", {"DOC-TEST-01", "DOC-TEST-02"}),
                           ("research", {"DOC-TEST-01", "DOC-TEST-02", "DOC-TEST-03"})):
            r = await call(kn, {"Authorization": f"Bearer {tok(role)}"}, "search_documents", q)
            got = {h["doc_id"] for h in r[2]["hits"]} if not r[0] else set()
            check(f"search_documents vai {role} thấy đúng {sorted(want)}", got == want, str(sorted(got)) if not r[0] else r[1])
        r = await call(kn, {"Authorization": f"Bearer {tok('viewer')}"}, "get_document", {"doc_id": "DOC-TEST-02"})
        check("viewer get_document tài liệu analyst -> FORBIDDEN", r[0] and r[1].startswith("FORBIDDEN:"), r[1])
        r = await call(kn, {"Authorization": f"Bearer {tok('analyst')}"}, "get_document", {"doc_id": "DOC-TEST-02"})
        check("analyst get_document tài liệu analyst", not r[0] and r[2]["doc_id"] == "DOC-TEST-02")
        r = await call(kn, {"Authorization": f"Bearer {tok('analyst')}"}, "get_document", {"doc_id": "DOC-NOPE"})
        check("get_document không có -> NOT_FOUND", r[0] and r[1].startswith("NOT_FOUND:"), r[1])
        head("5b. A2A trên research-agent thử (trỏ vào collection thử) -> completed")
        await a2a_checks("http://127.0.0.1:28191", expect_completed=True)
    finally:
        run("rm", "-f", "gw-test-knowledge", "gw-test-research")
        s, _ = http("DELETE", Q + "/collections/docs_gw_test", headers=qh)
        print("   đã dọn container thử và collection docs_gw_test (HTTP", s, ")")


async def a2a_checks(base, expect_completed):
    s, card = http("GET", base + "/.well-known/agent-card.json")
    check("agent card đọc không cần token", s == 200 and card.get("name") == "research-agent",
          f"skills={[k['id'] for k in card.get('skills', [])]}")
    msg = {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {
        "message": {"role": "user", "messageId": uuid.uuid4().hex, "kind": "message",
                    "parts": [{"kind": "text", "text": "Hạn mức tín dụng của khách SME tối đa là bao nhiêu?"}]},
        "configuration": {"blocking": True}}}
    s, _ = http("POST", base + "/", msg)
    check("POST không token -> 401", s == 401, f"HTTP {s}")
    s, _ = http("POST", base + "/", msg, {"Authorization": "Bearer sai"})
    check("POST token sai -> 401", s == 401, f"HTTP {s}")
    s, res = http("POST", base + "/", msg, {"Authorization": "Bearer " + E["A2A_TOKEN"]})
    r = res.get("result", {})
    state = (r.get("status") or {}).get("state")
    arts = {a.get("name"): a["parts"][0].get("text", "") for a in r.get("artifacts", [])}
    errmsg = ""
    if state == "failed":
        errmsg = "".join(p.get("text", "") for p in ((r["status"].get("message") or {}).get("parts") or []))
    print(f"   state={state} answer={arts.get('answer', '')[:200]!r} sources={arts.get('sources')} lỗi={errmsg!r}")
    if expect_completed:
        check("tác vụ completed có artifact answer + sources", state == "completed" and "answer" in arts and "sources" in arts)
        check("answer trích [DOC-", "[DOC-" in arts.get("answer", ""))
    else:
        check("tác vụ kết thúc (completed hoặc failed có thông điệp), không treo", state in ("completed", "failed"))


asyncio.run(main())
