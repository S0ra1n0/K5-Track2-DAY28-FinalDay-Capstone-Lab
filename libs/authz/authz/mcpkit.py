"""Khung chung cho 3 MCP server (streamable HTTP /mcp, /health, /metrics).

Mỗi tool được bọc bởi `guarded(tool)`: tự verify JWT từ header Authorization của CHÍNH request MCP
(không từ tham số tool), kiểm ma trận quyền, đếm metric, và trả lỗi dạng `FORBIDDEN: ...`.
Cần thêm: mcp, prometheus-client, starlette (chỉ các service MCP cài).
"""
from __future__ import annotations

import contextvars
import functools
import time

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

import authz

CALLS = Counter("day28_mcp_tool_calls_total", "Lời gọi công cụ MCP", ["server", "tool", "outcome"])
DENIED = Counter("day28_agent_tool_denied_total", "Công cụ bị từ chối theo vai trò", ["tool", "role"])
SECONDS = Histogram("day28_mcp_tool_seconds", "Thời gian xử lý công cụ MCP", ["server", "tool"])

_claims: contextvars.ContextVar[dict] = contextvars.ContextVar("claims")


class ToolFail(Exception):
    """Lỗi nghiệp vụ có chủ đích; `code` đứng đầu thông điệp (INVALID, NOT_FOUND, UNAVAILABLE...)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def claims() -> dict:
    """Claims đã verify của lời gọi hiện tại (chỉ dùng trong tool đã `guarded`)."""
    return _claims.get()


def _error(text: str) -> CallToolResult:
    # structuredContent bắt buộc có (outputSchema của tool là object) kẻo FastMCP từ chối kết quả lỗi
    return CallToolResult(isError=True, content=[TextContent(type="text", text=text)],
                          structuredContent={"error": text})


def make_server(name: str) -> FastMCP:
    mcp = FastMCP(
        name,
        host="0.0.0.0",
        port=8000,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    @mcp.custom_route("/metrics", methods=["GET"])
    async def metrics(_: Request) -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return mcp


def guarded(server: str, tool: str):
    """Decorator: xác thực + phân quyền + metric. Hàm tool PHẢI có tham số `ctx: Context`."""

    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kw):
            ctx = kw.get("ctx")
            t0 = time.perf_counter()
            outcome = "ok"
            try:
                req = ctx.request_context.request if ctx is not None else None
                header = req.headers.get("authorization") if req is not None else None
                try:
                    c = authz.verify(authz.bearer(header))
                except authz.AuthError as e:
                    outcome = "unauthorized"
                    return _error(f"UNAUTHORIZED: {e}")
                except authz.Forbidden as e:
                    outcome = "forbidden"
                    DENIED.labels(tool, "invalid").inc()
                    return _error(f"FORBIDDEN: {e}")
                if c["role"] not in authz.TOOL_ROLES[tool]:
                    outcome = "forbidden"
                    DENIED.labels(tool, c["role"]).inc()
                    return _error(f"FORBIDDEN: vai trò {c['role']} không được dùng công cụ {tool}")
                _claims.set(c)
                try:
                    return await fn(*args, **kw)
                except ToolFail as e:
                    outcome = e.code.lower()
                    return _error(f"{e.code}: {e}")
                except Exception as e:  # lỗi hạ tầng: báo ngắn, không lộ chi tiết nội bộ
                    outcome = "error"
                    return _error(f"UNAVAILABLE: {type(e).__name__} khi chạy {tool}")
            finally:
                CALLS.labels(server, tool, outcome).inc()
                SECONDS.labels(server, tool).observe(time.perf_counter() - t0)

        return wrapper

    return deco


__all__ = ["Context", "FastMCP", "ToolFail", "claims", "guarded", "make_server", "CallToolResult"]
