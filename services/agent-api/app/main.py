import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, Field
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import agent, auth, clients, config, mcp_client, obs
from .mcp_client import ToolError
from .metrics import CHAT_SECONDS, CHATS, DENIED, TOOL_CALLS

log = logging.getLogger("agent-api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
for noisy in ("httpx", "httpcore"):
    logging.getLogger(noisy).setLevel(logging.WARNING)  # URL có thể chứa tham số; tránh log thừa


@asynccontextmanager
async def lifespan(_):
    await agent.start()
    obs.init()
    yield
    obs.shutdown()
    await agent.stop()


app = FastAPI(title="agent-api", lifespan=lifespan)


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=64)


class ResumeIn(BaseModel):
    thread_id: str = Field(max_length=64)
    approve: bool


class ToolIn(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/metrics")
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/auth/login")
async def login(b: LoginIn):
    role = auth.check_login(b.username, b.password)
    if not role:
        raise HTTPException(401, "sai tên đăng nhập hoặc mật khẩu")
    return {"access_token": auth.issue(b.username, role), "token_type": "bearer", "role": role}


def _check_thread_id(t: str | None):
    if t is not None and not agent.valid_thread_id(t):
        raise HTTPException(422, "thread_id chỉ gồm chữ, số, . _ - (tối đa 64 ký tự)")


async def _timed(coro):
    t0 = time.monotonic()
    outcome = "error"
    try:
        out = await coro
        outcome = out["status"]
        return out
    except HTTPException:
        outcome = "rejected"
        raise
    except Exception as e:  # noqa: BLE001 - không lộ chi tiết nội bộ/khóa ra client
        log.error("chat lỗi: %s: %s", type(e).__name__, str(e)[:300])
        raise HTTPException(502, f"agent lỗi khi xử lý: {type(e).__name__}")
    finally:
        CHATS.labels(outcome).inc()
        CHAT_SECONDS.observe(time.monotonic() - t0)


@app.post("/chat")
async def chat(b: ChatIn, user: auth.User = Depends(auth.current_user)):
    _check_thread_id(b.thread_id)
    return await _timed(agent.chat(user, b.message, b.thread_id))


@app.post("/chat/resume")
async def chat_resume(b: ResumeIn, user: auth.User = Depends(auth.current_user)):
    if user.role not in ("analyst", "admin"):
        raise HTTPException(403, "chỉ analyst/admin được duyệt")
    _check_thread_id(b.thread_id)

    async def go():
        out = await agent.resume(user, b.thread_id, b.approve)
        if out.get("error") == "no_pending":
            raise HTTPException(409, "thread không có yêu cầu nào đang chờ duyệt")
        return out
    return await _timed(go())


@app.get("/threads/{thread_id}")
async def thread(thread_id: str, user: auth.User = Depends(auth.current_user)):
    info = await agent.thread_info(user, thread_id) if agent.valid_thread_id(thread_id) else None
    if not info:
        raise HTTPException(404, "không có thread này")
    return info


LOCAL_TOOLS = {"run_python", "ask_research_agent"}


@app.post("/tools/call")
async def tools_call(b: ToolIn, user: auth.User = Depends(auth.current_user)):
    """Gọi công cụ với JWT của người gọi (bộ test dùng để đọc sự thật độc lập)."""
    if b.tool not in auth.PERMS:
        raise HTTPException(404, f"công cụ không tồn tại: {b.tool}")
    if b.tool == "create_credit_request":
        # Ghi chỉ qua /chat (guard + interrupt + người duyệt + idempotency_key do hệ thống tính), không qua /tools/call.
        DENIED.labels(tool=b.tool, role=user.role).inc()
        raise HTTPException(403, "create_credit_request chỉ tạo được qua /chat có người duyệt, không gọi trực tiếp")
    if not auth.allowed(b.tool, user.role):
        DENIED.labels(tool=b.tool, role=user.role).inc()
        raise HTTPException(403, f"vai trò {user.role} không có quyền dùng {b.tool}")
    try:
        if b.tool == "run_python":
            result = await clients.sandbox_run(str(b.args.get("code", "")))
        elif b.tool == "ask_research_agent":
            result = await clients.ask_research(str(b.args.get("question", "")))
        else:
            specs = await mcp_client.discover()
            spec = next((s for s in specs if s.short == b.tool), None)
            if not spec:
                raise HTTPException(404, f"MCP không có công cụ {b.tool}")
            result = await mcp_client.call(spec, b.args, user)
    except ToolError as e:
        if str(e).upper().startswith("FORBIDDEN"):
            DENIED.labels(tool=b.tool, role=user.role).inc()
            TOOL_CALLS.labels(b.tool, "denied").inc()
            raise HTTPException(403, str(e)[:300])
        TOOL_CALLS.labels(b.tool, "error").inc()
        raise HTTPException(400, str(e)[:500])
    TOOL_CALLS.labels(b.tool, "ok").inc()
    return {"tool": b.tool, "result": result}


@app.get("/sandbox/probe")
async def sandbox_probe(user: auth.User = Depends(auth.current_user)):
    try:
        return await clients.sandbox_probe()
    except ToolError as e:
        raise HTTPException(502, str(e))
