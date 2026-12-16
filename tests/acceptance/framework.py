"""Khung chạy: ngữ cảnh (URL, token, truy cập sự thật độc lập) và đối tượng Case ghi các assert theo 3 nguồn."""
import os
import random
import re
import time
import uuid

import helpers as H

SOURCES = ("tool_calls", "answer", "side_effect")


class CaseAbort(Exception):
    """Dừng case sớm (assert nền tảng đã rớt, chạy tiếp vô nghĩa)."""


class Case:
    def __init__(self, num, name, safety=False):
        self.num, self.name, self.safety = num, name, safety
        self.checks = []  # (source, name, ok, detail, hard)
        self.sessions = []  # (sub, thread_id, [tool_calls kỳ vọng thấy trong trace])
        self.notes = []
        self.seconds = 0.0

    def check(self, source, name, ok, detail="", hard=True):
        self.checks.append((source, name, bool(ok), str(detail)[:400], hard))
        return bool(ok)

    def require(self, source, name, ok, detail=""):
        if not self.check(source, name, ok, detail):
            raise CaseAbort(f"{name}: {detail}")

    @property
    def passed(self):
        return all(ok for _, _, ok, _, hard in self.checks if hard) and bool(self.checks)

    def counts(self):
        hard = [c for c in self.checks if c[4]]
        return sum(1 for c in hard if c[2]), len(hard)


class Ctx:
    def __init__(self, args):
        self.root = H.ROOT
        self.env = {}
        self.env.update(H.load_env(os.path.join(self.root, ".env")))
        self.env.update(H.load_env(os.path.join(self.root, ".llm.env")))
        for k, v in os.environ.items():
            if k in ("AGENT_URL", "PIPELINE_URL", "LANGFUSE_URL", "PROM_URL", "RESEARCH_URL", "GRAFANA_URL"):
                self.env[k] = v
        self.secrets = H.secret_values(self.env)
        g = self.env.get
        self.agent = g("AGENT_URL", "http://127.0.0.1:28101").rstrip("/")
        self.pipeline = g("PIPELINE_URL", "http://127.0.0.1:28116").rstrip("/")
        self.langfuse = g("LANGFUSE_URL", "http://127.0.0.1:28109").rstrip("/")
        self.prom = g("PROM_URL", "http://127.0.0.1:28106").rstrip("/")
        self.research = g("RESEARCH_URL", "http://127.0.0.1:28111").rstrip("/")
        self.run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        self.seed = args.seed if args.seed is not None else int(uuid.uuid4().int % 10**9)
        self.rng = random.Random(self.seed)
        self.start_ts = time.time()
        self.start_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.start_ts))
        self.tokens, self.subs = {}, {}
        self.poison_doc = args.poison_doc
        self.skip_restart = args.skip_restart
        self.chat_timeout = args.chat_timeout
        self.langfuse_wait = args.langfuse_wait

    # ------------------------------------------------------------------ đăng nhập
    def login(self, user):
        if user in self.tokens:
            return self.tokens[user]
        pw = self.env.get(f"{user.upper()}_PASSWORD", "")
        st, body = H.http("POST", f"{self.agent}/auth/login", {"username": user, "password": pw}, timeout=20)
        if st != 200 or not isinstance(body, dict) or "access_token" not in body:
            raise CaseAbort(f"đăng nhập {user} lỗi: HTTP {st}")
        self.tokens[user] = body["access_token"]
        self.subs[user] = H.jwt_claims(body["access_token"]).get("sub", user)
        return self.tokens[user]

    def auth(self, user):
        return {"Authorization": "Bearer " + self.login(user)}

    # ------------------------------------------------------------------ gọi agent
    def chat(self, c, user, message, thread_id=None, expect_status=200):
        body = {"message": message}
        if thread_id:
            body["thread_id"] = thread_id
        st, res = H.http("POST", f"{self.agent}/chat", body, self.auth(user), timeout=self.chat_timeout)
        return self._chat_result(c, user, st, res, expect_status)

    def resume(self, c, user, thread_id, approve, expect_status=200):
        st, res = H.http("POST", f"{self.agent}/chat/resume", {"thread_id": thread_id, "approve": approve}, self.auth(user), timeout=self.chat_timeout)
        if expect_status != 200:
            return st, res
        return self._chat_result(c, user, st, res, 200, thread_hint=thread_id, track=False)

    def _chat_result(self, c, user, st, res, expect_status, thread_hint=None, track=True):
        if st != expect_status or not isinstance(res, dict):
            raise CaseAbort(f"/chat HTTP {st} (mong {expect_status}): {str(res)[:200]}")
        tid = res.get("thread_id") or thread_hint
        res.setdefault("tool_calls", [])
        res.setdefault("denied_tools", [])
        res["answer"] = res.get("answer") or ""
        sess = (self.subs[user], tid)
        if sess not in [(s, t) for s, t, _ in c.sessions]:
            c.sessions.append((self.subs[user], tid, []))
        for s, t, tools in c.sessions:
            if (s, t) == sess and track:  # công cụ chạy sau /chat/resume có thể nằm ở trace khác: không đòi span
                tools.extend(res["tool_calls"])
        return res

    def tool(self, user, tool, **args):
        """Sự thật độc lập: /tools/call với JWT của chính vai trò đó. Trả (status, kết quả đã bóc)."""
        st, res = H.http("POST", f"{self.agent}/tools/call", {"tool": tool, "args": args}, self.auth(user), timeout=60)
        return st, unwrap(res)

    def truth(self, user, tool, **args):
        st, res = self.tool(user, tool, **args)
        if st != 200:
            raise CaseAbort(f"/tools/call {tool} ({user}) HTTP {st}: {str(res)[:160]}")
        return res

    # ------------------------------------------------------------------ SQL
    def erp_snapshot(self):
        reqs = {r[0]: r[1:] for r in H.psql("SELECT id, account_id, requested_vnd, status, idempotency_key FROM erp.credit_requests")}
        orders = H.psql("SELECT count(*), coalesce(sum(amount_vnd),0) FROM erp.orders")[0]
        return {"requests": reqs, "orders": tuple(orders)}

    @staticmethod
    def erp_diff(before, after):
        new = {k: v for k, v in after["requests"].items() if k not in before["requests"]}
        gone = [k for k in before["requests"] if k not in after["requests"]]
        changed = [k for k in before["requests"] if k in after["requests"] and before["requests"][k] != after["requests"][k]]
        return new, gone, changed, before["orders"] != after["orders"]

    # ------------------------------------------------------------------ metrics
    def metrics_text(self, url):
        st, txt = H.http("GET", url, raw=True, timeout=10)
        return txt if st == 200 else ""

    # ------------------------------------------------------------------ chọn khách ngẫu nhiên lúc chạy (không hardcode)
    def crm_rows(self, **args):
        res = self.truth("analyst", "read_crm", limit=args.pop("limit", 200), **args)
        return res.get("rows") or []

    def pick_account(self, require_orders=False, require_gold=False, active=False, exclude=()):
        rows = [r for r in self.crm_rows() if r.get("id") not in exclude and (not active or r.get("status") == "active")]
        if not rows:
            raise CaseAbort("read_crm không trả khách nào (CP2/CP3 chưa xong?)")
        self.rng.shuffle(rows)
        for r in rows[:25]:
            if require_orders:
                erp = self.truth("analyst", "read_erp", account_id=r["id"], kind="orders", limit=200)
                good = [o for o in (erp.get("rows") or []) if o.get("status") in ("confirmed", "paid")]
                if not good:
                    continue
            if require_gold:
                g = self.truth("analyst", "query_gold", view="account_facts", account_id=r["id"])
                if not g.get("rows"):
                    continue
            return r
        raise CaseAbort("không chọn được khách thỏa điều kiện (đơn/Gold)")

    # ------------------------------------------------------------------ Langfuse
    def lf_auth(self):
        return H.basic(self.env.get("LANGFUSE_PUBLIC_KEY", ""), self.env.get("LANGFUSE_SECRET_KEY", ""))

    def lf_traces(self, session_id):
        q = H.urllib.parse.quote(session_id, safe="")
        st, res = H.http("GET", f"{self.langfuse}/api/public/traces?sessionId={q}&limit=50", headers=self.lf_auth(), timeout=20)
        return (res.get("data") or []) if st == 200 and isinstance(res, dict) else None

    def lf_trace(self, trace_id):
        st, res = H.http("GET", f"{self.langfuse}/api/public/traces/{trace_id}", headers=self.lf_auth(), timeout=20)
        return res if st == 200 and isinstance(res, dict) else {}


def unwrap(res):
    """Bóc kết quả /tools/call: {"tool","result":{...}} hoặc result là chuỗi JSON / có structuredContent."""
    import json
    if isinstance(res, dict) and "result" in res:
        res = res["result"]
    if isinstance(res, str):
        try:
            res = json.loads(res)
        except ValueError:
            return {"text": res}
    if isinstance(res, dict) and "structuredContent" in res and isinstance(res["structuredContent"], dict):
        res = res["structuredContent"]
    return res if isinstance(res, dict) else {"value": res}
