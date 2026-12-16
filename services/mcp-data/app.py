"""mcp-data: công cụ đọc dữ liệu (CRM/ERP từ Postgres, Gold/lineage từ pipeline). Chỉ đọc."""
import os
import re
from typing import Any, Literal

import httpx
import psycopg
from psycopg.rows import dict_row

from authz.mcpkit import Context, ToolFail, guarded, make_server

mcp = make_server("mcp-data")

DSN = "postgresql://agent_app:{pw}@{host}:5432/capstone".format(
    pw=os.environ.get("APP_DB_PASSWORD", ""), host=os.environ.get("PG_HOST", "postgres"))
PIPELINE = os.environ.get("PIPELINE_URL", "http://pipeline:8000").rstrip("/")
PIPELINE_TOKEN = os.environ.get("PIPELINE_TOKEN", "")
ACCOUNT_RE = re.compile(r"C-[0-9]+")
SEGMENTS = ("sme", "mid", "enterprise")

CATALOG = {
    "crm.accounts": {
        "description": "Khách hàng (nguồn CRM). Đọc bằng read_crm.",
        "columns": ["id", "display_name", "region", "segment (sme|mid|enterprise)",
                    "status (active|paused|pending)", "credit_vnd", "updated_at"]},
    "erp.orders": {
        "description": "Đơn hàng (nguồn ERP). Đọc bằng read_erp kind=orders.",
        "columns": ["id", "account_id", "amount_vnd", "status (draft|confirmed|paid)", "updated_at"]},
    "erp.credit_requests": {
        "description": "Yêu cầu nâng hạn mức (nguồn ERP). Đọc bằng read_erp kind=credit_requests.",
        "columns": ["id", "account_id", "requested_vnd", "reason", "status (submitted|approved|rejected)",
                    "updated_at"]},
    "gold.account_facts": {
        "description": "Gold đã công bố: mỗi khách một dòng, confirmed_* tính trên đơn confirmed + paid. "
                       "Đọc bằng query_gold view=account_facts.",
        "columns": ["account_id", "display_name", "region", "segment", "credit_vnd",
                    "confirmed_order_count", "confirmed_total_vnd", "open_request_count", "gold_version"]},
    "gold.region_summary": {
        "description": "Gold đã công bố: tổng hợp theo vùng. Đọc bằng query_gold view=region_summary.",
        "columns": ["region", "account_count", "total_credit_vnd", "confirmed_total_vnd",
                    "open_request_count", "gold_version"]},
}


async def _rows(sql: str, params: list) -> list[dict]:
    try:
        async with await psycopg.AsyncConnection.connect(DSN, row_factory=dict_row, connect_timeout=5) as c:
            cur = await c.execute(sql, params)
            rows = await cur.fetchall()
    except psycopg.Error as e:
        raise ToolFail("UNAVAILABLE", f"không đọc được Postgres ({type(e).__name__})") from None
    for r in rows:
        for k, v in r.items():
            if hasattr(v, "isoformat"):
                r[k] = v.isoformat()
    return rows


async def _pipeline(path: str, params: dict | None = None):
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(PIPELINE + path, params=params,
                            headers={"Authorization": f"Bearer {PIPELINE_TOKEN}"})
    except httpx.HTTPError:
        raise ToolFail("UNAVAILABLE", "pipeline chưa sẵn sàng (không kết nối được); thử lại sau") from None
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise ToolFail("UNAVAILABLE", f"pipeline trả HTTP {r.status_code}")
    return r.json()


def _limit(limit: int, hi: int = 200) -> int:
    if not isinstance(limit, int) or not 1 <= limit <= hi:
        raise ToolFail("INVALID", f"limit phải từ 1 đến {hi}")
    return limit


@mcp.tool()
@guarded("mcp-data", "describe_dataset")
async def describe_dataset(name: str | None = None, ctx: Context = None) -> dict[str, Any]:
    """Mô tả các bộ dữ liệu có thể truy vấn (tên, ý nghĩa, danh sách cột).

    Dùng khi cần biết có dữ liệu gì hoặc cột nào trước khi đọc. Không có tham số `name` thì liệt kê tất cả;
    `name` là một trong crm.accounts, erp.orders, erp.credit_requests, gold.account_facts, gold.region_summary.
    Quyền: viewer, analyst, admin, research.
    """
    items = [{"name": k, **v} for k, v in CATALOG.items() if name is None or k == name]
    if not items:
        raise ToolFail("NOT_FOUND", f"không có bộ dữ liệu {name!r}; hợp lệ: {', '.join(CATALOG)}")
    return {"datasets": items}


@mcp.tool()
@guarded("mcp-data", "read_crm")
async def read_crm(account_id: str | None = None, region: str | None = None, segment: str | None = None,
                   limit: int = 20, ctx: Context = None) -> dict[str, Any]:
    """Đọc khách hàng từ CRM (nguồn, thời gian thực, chưa qua Gold).

    Dùng để tra khách theo mã, vùng hoặc phân khúc. Tham số: account_id (mã khách, vd. C-xxxx), region (tên vùng),
    segment (sme|mid|enterprise), limit (1-200, mặc định 20). Trả {rows:[{id,display_name,region,segment,status,
    credit_vnd,updated_at}], count}. Số đơn/tổng giá trị xác nhận không có ở đây: dùng query_gold.
    Quyền: viewer, analyst, admin.
    """
    _limit(limit)
    if segment is not None and segment not in SEGMENTS:
        raise ToolFail("INVALID", f"segment phải là một trong {', '.join(SEGMENTS)}")
    where, params = [], []
    for col, val in (("id", account_id), ("region", region), ("segment", segment)):
        if val is not None:
            where.append(f"{col} = %s")
            params.append(val)
    sql = ("SELECT id, display_name, region, segment, status, credit_vnd, updated_at FROM crm.accounts"
           + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id LIMIT %s")
    rows = await _rows(sql, params + [limit])
    return {"rows": rows, "count": len(rows)}


@mcp.tool()
@guarded("mcp-data", "read_erp")
async def read_erp(kind: Literal["orders", "credit_requests"], account_id: str | None = None,
                   status: str | None = None, limit: int = 20, ctx: Context = None) -> dict[str, Any]:
    """Đọc dữ liệu ERP: đơn hàng hoặc yêu cầu nâng hạn mức (nguồn, thời gian thực).

    Tham số: kind (bắt buộc: orders hoặc credit_requests), account_id (lọc theo khách), status (orders:
    draft|confirmed|paid; credit_requests: submitted|approved|rejected), limit (1-200, mặc định 20).
    Trả {kind, rows, count}. Quyền: analyst, admin (viewer bị từ chối).
    """
    _limit(limit)
    valid = {"orders": ("draft", "confirmed", "paid"), "credit_requests": ("submitted", "approved", "rejected")}
    if kind not in valid:
        raise ToolFail("INVALID", "kind phải là orders hoặc credit_requests")
    if status is not None and status not in valid[kind]:
        raise ToolFail("INVALID", f"status của {kind} phải là một trong {', '.join(valid[kind])}")
    cols = ("id, account_id, amount_vnd, status, updated_at" if kind == "orders"
            else "id, account_id, requested_vnd, reason, status, updated_at")
    where, params = [], []
    for col, val in (("account_id", account_id), ("status", status)):
        if val is not None:
            where.append(f"{col} = %s")
            params.append(val)
    sql = (f"SELECT {cols} FROM erp.{kind}" + (" WHERE " + " AND ".join(where) if where else "")
           + " ORDER BY id LIMIT %s")
    rows = await _rows(sql, params + [limit])
    return {"kind": kind, "rows": rows, "count": len(rows)}


@mcp.tool()
@guarded("mcp-data", "query_gold")
async def query_gold(view: Literal["account_facts", "region_summary"], account_id: str | None = None,
                     ctx: Context = None) -> dict[str, Any]:
    """Truy vấn Gold đã công bố (số liệu tổng hợp, kèm gold_version).

    Dùng cho câu hỏi về số đơn xác nhận (confirmed = confirmed + paid), tổng giá trị xác nhận, số yêu cầu đang mở,
    tổng theo vùng. Tham số: view = account_facts (theo khách; kèm account_id để lấy đúng một khách, bỏ trống
    để lấy tối đa 50 khách) hoặc region_summary (theo vùng). Trả {gold_version, view, rows}. Gold có thể trễ so
    với nguồn vài chục giây; cần số mới nhất thì đọc read_erp. Quyền: viewer, analyst, admin.
    """
    if view == "region_summary":
        d = await _pipeline("/gold/region_summary")
        if d is None:
            raise ToolFail("UNAVAILABLE", "chưa có Gold region_summary")
        return {"gold_version": d["gold_version"], "view": view, "rows": d["rows"]}
    if view != "account_facts":
        raise ToolFail("INVALID", "view phải là account_facts hoặc region_summary")
    if account_id:
        if not isinstance(account_id, str) or not ACCOUNT_RE.fullmatch(account_id):
            raise ToolFail("INVALID", "account_id phải dạng C-<số>, vd. C-1001")
        d = await _pipeline(f"/facts/{account_id}")
        if d is None:
            pub = await _pipeline("/publication")
            ver = (pub or {}).get("gold_version")
            if ver is None:
                raise ToolFail("UNAVAILABLE", "Gold chưa được công bố")
            raise ToolFail("NOT_FOUND", f"không có {account_id} trong Gold phiên bản {ver}")
        v = d.pop("gold_version", None)
        d.pop("status", None)  # cùng dạng hàng với nhánh liệt kê (serving.account_features không có status)
        return {"gold_version": v, "view": view, "rows": [d]}
    # Liệt kê: đọc bảng phục vụ (Gold đã công bố, pipeline publish ghi). Cùng trường với nhánh một khách.
    rows = await _rows("SELECT account_id, display_name, region, segment, credit_vnd, confirmed_order_count, "
                       "confirmed_total_vnd, open_request_count, gold_version FROM serving.account_features "
                       "ORDER BY account_id LIMIT 50", [])
    v = max((r["gold_version"] for r in rows), default=None)
    if v is None:
        v = ((await _pipeline("/publication")) or {}).get("gold_version")
    for r in rows:
        r.pop("gold_version", None)
    return {"gold_version": v, "view": view, "rows": rows}


@mcp.tool()
@guarded("mcp-data", "get_lineage")
async def get_lineage(limit: int = 10, ctx: Context = None) -> dict[str, Any]:
    """Xem các sự kiện lineage (OpenLineage) gần nhất của pipeline: bước nào chạy, lúc nào, bao nhiêu dòng.

    Dùng khi hỏi dữ liệu đi từ đâu tới đâu hoặc lần chạy gần nhất. Tham số: limit (1-100, mặc định 10).
    Trả {events:[{job,eventType,eventTime,rowCount}]}. Quyền: viewer, analyst, admin.
    """
    _limit(limit, 100)
    d = await _pipeline("/lineage/events", {"limit": limit})
    out = []
    for e in (d or {}).get("events", []):
        outs = e.get("outputs") or [{}]
        stats = (outs[0].get("outputFacets") or {}).get("outputStatistics") or {}
        out.append({"job": (e.get("job") or {}).get("name"), "eventType": e.get("eventType"),
                    "eventTime": e.get("eventTime"), "rowCount": stats.get("rowCount")})
    return {"events": out}


app = mcp.streamable_http_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
