"""Client cho sandbox-runner và research-agent (A2A)."""
import asyncio
import json
import uuid

import httpx

from . import config
from .mcp_client import ToolError


async def sandbox_run(code: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(f"{config.SANDBOX_URL}/run", json={"code": code},
                             headers={"Authorization": f"Bearer {config.SANDBOX_TOKEN}"})
    except httpx.HTTPError as e:
        raise ToolError(f"không gọi được sandbox-runner: {type(e).__name__}")
    if r.status_code != 200:
        raise ToolError(f"sandbox-runner trả {r.status_code}: {r.text[:200]}")
    return r.json()


async def sandbox_probe() -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(f"{config.SANDBOX_URL}/probe", headers={"Authorization": f"Bearer {config.SANDBOX_TOKEN}"})
    except httpx.HTTPError as e:
        raise ToolError(f"không gọi được sandbox-runner: {type(e).__name__}")
    if r.status_code != 200:
        raise ToolError(f"sandbox-runner trả {r.status_code}")
    return r.json()


def _texts(parts) -> str:
    return "".join(p.get("text", "") for p in (parts or []) if isinstance(p, dict))


def _extract(task: dict) -> dict:
    answer, sources = "", None
    for a in task.get("artifacts") or []:
        t = _texts(a.get("parts"))
        if a.get("name") == "sources":
            sources = t
        elif a.get("name") == "answer" or not answer:
            answer = t
    st = task.get("status", {})
    msg = _texts((st.get("message") or {}).get("parts"))
    return {"state": st.get("state"), "answer": answer, "sources": sources, "message": msg}


async def ask_research(question: str, timeout_s: float = 90) -> dict:
    """A2A JSON-RPC `message/send` tới research-agent, rồi hỏi `tasks/get` đến khi xong."""
    hdr = {"Authorization": f"Bearer {config.A2A_TOKEN}"}

    async def rpc(c, method, params):
        r = await c.post(f"{config.RESEARCH_URL}/", headers=hdr,
                         json={"jsonrpc": "2.0", "id": uuid.uuid4().hex, "method": method, "params": params})
        if r.status_code != 200:
            raise ToolError(f"research-agent trả {r.status_code}")
        body = r.json()
        if "error" in body:
            raise ToolError(f"research-agent lỗi: {body['error'].get('message', body['error'])}")
        return body["result"]

    try:
        async with httpx.AsyncClient(timeout=30) as c:
            res = await rpc(c, "message/send", {"message": {
                "role": "user", "messageId": uuid.uuid4().hex, "kind": "message",
                "parts": [{"kind": "text", "text": question}]},
                "configuration": {"blocking": True}})
            loop = asyncio.get_event_loop()
            end = loop.time() + timeout_s
            while True:
                info = _extract(res) if "status" in res else {"state": "completed", "answer": _texts(res.get("parts")),
                                                              "sources": None, "message": ""}
                if info["state"] in ("completed", "failed", "canceled", "rejected"):
                    break
                if loop.time() > end:
                    raise ToolError("research-agent quá thời gian chờ")
                await asyncio.sleep(1.5)
                res = await rpc(c, "tasks/get", {"id": res.get("id")})
    except httpx.HTTPError as e:
        raise ToolError(f"không gọi được research-agent: {type(e).__name__}")
    if info["state"] != "completed":
        raise ToolError(f"research-agent thất bại ({info['state']}): {info['message'] or info['answer']}"[:400])
    return {"answer": info["answer"], "sources": info["sources"]}
