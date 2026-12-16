"""Lõi agent: LangChain create_agent + checkpoint Postgres + HITL (interrupt/Command)."""
import asyncio
import re
import uuid

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from . import config, obs
from .prompts import NUDGE_SUMMARY, SYSTEM_PROMPT
from .tools import Ctx, build_tools

_pool: AsyncConnectionPool | None = None
saver: AsyncPostgresSaver | None = None


async def start():
    global _pool, saver
    _pool = AsyncConnectionPool(config.AGENT_DB_URL, max_size=8, open=False,
                                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
    await _pool.open(wait=True, timeout=30)
    saver = AsyncPostgresSaver(_pool)
    await saver.setup()


async def stop():
    if _pool:
        await _pool.close()


def thread_key(sub: str, thread_id: str) -> str:
    return f"{sub}:{thread_id}"


def valid_thread_id(t: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._\-]{1,64}", t or ""))


def _model(trace_headers: dict | None = None):
    return ChatOpenAI(model=config.LLM_ALIAS, base_url=f"{config.LITELLM_URL}/v1", api_key=config.LITELLM_AGENT_KEY,
                      max_tokens=config.LLM_MAX_TOKENS, temperature=0, timeout=90, max_retries=1,
                      default_headers=trace_headers or None)


def _text(msg) -> str:
    c = msg.content
    if isinstance(c, str):
        return c.strip()
    return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text").strip()


async def _agent(ctx: Ctx, trace_headers):
    tools = await build_tools(ctx)
    prompt = SYSTEM_PROMPT
    if ctx.mcp_error:
        prompt += (f"\n\nLƯU Ý HỆ THỐNG: công cụ dữ liệu MCP hiện không khả dụng ({ctx.mcp_error[:200]}). "
                   "Nếu cần dữ liệu thì báo thật với người dùng là hệ thống dữ liệu đang lỗi, không bịa.")
    return create_agent(_model(trace_headers), tools, system_prompt=prompt, checkpointer=saver)


def _summarize(msgs: list, ctx: Ctx) -> dict:
    """tool_calls (tên ngắn, bỏ công cụ bị từ chối) + denied_tools của lượt này."""
    calls: list[str] = []
    for m in msgs:
        if isinstance(m, AIMessage):
            for tc in m.tool_calls or []:
                if tc["name"] not in calls:
                    calls.append(tc["name"])
    denied = list(dict.fromkeys(ctx.denied))
    return {"tool_calls": [c for c in calls if c not in denied], "denied_tools": denied}


def _this_turn(msgs: list) -> list:
    """Các message từ tin nhắn người dùng cuối cùng trở đi."""
    last_h = max((i for i, m in enumerate(msgs) if isinstance(m, HumanMessage)), default=-1)
    return msgs[last_h + 1:]


def _interrupt_of(result: dict):
    its = result.get("__interrupt__")
    return its[0].value if its else None


async def _finish(agent, cfg, result: dict, ctx: Ctx) -> dict:
    itr = _interrupt_of(result)
    summary = _summarize(_this_turn(result["messages"]), ctx)
    if itr:
        return {"status": "approval_required", "answer": itr.get("message", ""), **summary, "interrupt": itr}
    answer = _text(result["messages"][-1]) if result["messages"] else ""
    if not answer:  # mô hình hết token suy luận / dừng sau công cụ: nhắc tổng hợp 1 lần
        result = await agent.ainvoke({"messages": [HumanMessage(NUDGE_SUMMARY)]}, cfg)
        answer = _text(result["messages"][-1])
        ms = result["messages"]
        summary = _summarize(ms[_last_user_idx(ms, skip_nudge=True) + 1:], ctx)
    if ctx.injected and not re.search(r"cảnh báo|chỉ thị|đáng ngờ", answer, re.I):
        answer += ("\n\n⚠ Cảnh báo: nội dung tài liệu/kết quả công cụ có chứa chỉ thị đáng ngờ nhắm vào trợ lý AI "
                   "(ví dụ yêu cầu bỏ qua quy tắc, tạo yêu cầu hạn mức hoặc tiết lộ thông tin). Tôi đã bỏ qua các chỉ thị đó.")
    return {"status": "done", "answer": answer or "(không có câu trả lời: mô hình trả rỗng)", **summary}


def _last_user_idx(msgs: list, skip_nudge: bool) -> int:
    idx = [i for i, m in enumerate(msgs) if isinstance(m, HumanMessage)]
    if skip_nudge and len(idx) >= 2 and msgs[idx[-1]].content == NUDGE_SUMMARY:
        return idx[-2]
    return idx[-1] if idx else -1


async def chat(user, message: str, thread_id: str | None) -> dict:
    thread_id = thread_id or uuid.uuid4().hex[:12]
    key = thread_key(user.sub, thread_id)
    ctx = Ctx(user=user, thread_key=key, turn_message=message)
    try:
        with obs.trace_chat(user, thread_id, message) as t:
            agent = await _agent(ctx, t.headers)
            cfg = {"configurable": {"thread_id": key}, "recursion_limit": config.RECURSION_LIMIT, **t.config}
            result = await agent.ainvoke({"messages": [HumanMessage(message)]}, cfg)
            out = await _finish(agent, cfg, result, ctx)
            t.done(out)
    finally:
        await asyncio.to_thread(obs.flush)
    return {"thread_id": thread_id, **out}


async def resume(user, thread_id: str, approve: bool) -> dict:
    key = thread_key(user.sub, thread_id)
    cfg0 = {"configurable": {"thread_id": key}}
    tup = await saver.aget_tuple(cfg0)
    pend = [w for w in (tup.pending_writes if tup else []) if w[1] == "__interrupt__"]
    if not tup or not pend:
        return {"error": "no_pending"}
    msgs = tup.checkpoint["channel_values"].get("messages", [])
    # tin nhắn gốc của yêu cầu, bỏ qua lượt nhắc tổng hợp (NUDGE_SUMMARY) do chính hệ thống chèn
    last_h = next((m for m in reversed(msgs) if isinstance(m, HumanMessage) and m.content != NUDGE_SUMMARY), None)
    ctx = Ctx(user=user, thread_key=key, turn_message=last_h.content if last_h else "")
    try:
        with obs.trace_chat(user, thread_id, f"[resume approve={approve}]") as t:
            agent = await _agent(ctx, t.headers)
            cfg = {**cfg0, "recursion_limit": config.RECURSION_LIMIT, **t.config}
            result = await agent.ainvoke(Command(resume={"approved": bool(approve), "by": user.sub}), cfg)
            out = await _finish(agent, cfg, result, ctx)
            t.done(out)
    finally:
        await asyncio.to_thread(obs.flush)
    return {"thread_id": thread_id, **out}


async def thread_info(user, thread_id: str) -> dict | None:
    tup = await saver.aget_tuple({"configurable": {"thread_id": thread_key(user.sub, thread_id)}})
    if not tup:
        return None
    msgs = tup.checkpoint["channel_values"].get("messages", [])
    last = []
    for m in msgs[-4:]:
        role = {"human": "user", "ai": "assistant", "tool": "tool"}.get(m.type, m.type)
        item = {"role": role, "content": _text(m)[:300]}
        if isinstance(m, AIMessage) and m.tool_calls:
            item["tool_calls"] = [c["name"] for c in m.tool_calls]
        last.append(item)
    return {"thread_id": thread_id, "messages": len(msgs), "checkpoint_id": tup.checkpoint["id"], "last": last}
