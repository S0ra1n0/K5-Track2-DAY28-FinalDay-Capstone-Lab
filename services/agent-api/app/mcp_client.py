"""Client MCP (streamable HTTP). MCP_MODE=direct gọi thẳng 3 server; litellm đi qua LiteLLM /mcp.

Cả hai chế độ đều gắn JWT NGƯỜI DÙNG (không dùng khóa dịch vụ để gọi công cụ)."""
import json
import re
import time
from dataclasses import dataclass
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from . import auth, config

SERVERS = ("data", "knowledge", "actions")


class ToolError(Exception):
    """Công cụ trả lỗi (isError) hoặc không gọi được."""


@dataclass
class Spec:
    short: str          # tên ngắn trả cho người dùng (read_crm)
    full: str           # tên khi gọi MCP (litellm: data-read_crm)
    server: str
    description: str
    schema: dict


def short_name(full: str) -> str:
    """`data-read_crm` / `mcp_data-read_crm` -> `read_crm`."""
    return re.split(r"[-/:.]", full)[-1] if re.search(r"[-/:.]", full) else full


def _endpoints(jwt_token: str):
    """[(server, url, headers)]"""
    if config.MCP_MODE == "direct":
        return [(s, config.MCP_URLS[s], {"Authorization": f"Bearer {jwt_token}"}) for s in SERVERS]
    hdr = {"Authorization": f"Bearer {config.LITELLM_AGENT_KEY}"}
    for s in SERVERS:
        hdr[config.LITELLM_MCP_AUTH_HEADER.format(server=s)] = f"Bearer {jwt_token}"
    return [("litellm", config.LITELLM_MCP_URL, hdr)]


async def _with_session(url: str, headers: dict, fn):
    async with streamablehttp_client(url, headers=headers, timeout=20, sse_read_timeout=60) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


_cache: dict[str, Any] = {"t": 0.0, "specs": None}


async def discover(user: auth.User | None = None) -> list[Spec]:
    """Danh sách công cụ + schema. Dùng token nội bộ role=viewer (quyền thấp nhất; tools/list không lọc theo vai trò) CHỈ để liệt kê (không gọi công cụ),
    để viewer vẫn thấy tên/schema công cụ bị cấm và nhận được thông điệp TỪ CHỐI rõ ràng."""
    if _cache["specs"] and time.time() - _cache["t"] < 300:
        return _cache["specs"]
    token = auth.issue("agent-api-discovery", "viewer", ttl=60)
    specs: list[Spec] = []
    errors: list[str] = []
    for server, url, headers in _endpoints(token):
        async def lst(s):
            return (await s.list_tools()).tools
        try:
            tools = await _with_session(url, headers, lst)
        except Exception as e:  # noqa: BLE001 - một server lỗi không làm mất các server còn lại
            errors.append(f"{server}: {type(e).__name__}")
            continue
        for t in tools:
            sh = short_name(t.name)
            if sh in auth.PERMS and not any(x.short == sh for x in specs):
                specs.append(Spec(sh, t.name, server, t.description or "", dict(t.inputSchema or {})))
    if not specs:
        raise ToolError("không liệt kê được công cụ MCP (" + "; ".join(errors) + ")")
    if not errors:
        _cache.update(t=time.time(), specs=specs)
    return specs


def _result_to_obj(res) -> Any:
    texts = [c.text for c in res.content if getattr(c, "type", "") == "text"]
    text = "\n".join(texts)
    if res.isError:
        raise ToolError(text or "công cụ trả lỗi")
    sc = getattr(res, "structuredContent", None)
    if sc is not None:
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    try:
        return json.loads(text)
    except ValueError:
        return text


async def call(spec: Spec, args: dict, user: auth.User) -> Any:
    for server, url, headers in _endpoints(user.token):
        if server not in ("litellm", spec.server):
            continue

        async def go(s):
            return await s.call_tool(spec.full, args)
        try:
            res = await _with_session(url, headers, go)
        except ToolError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ToolError(f"lỗi gọi MCP ({spec.short}): {type(e).__name__}: {e}")
        return _result_to_obj(res)
    raise ToolError(f"không có endpoint cho {spec.short}")
