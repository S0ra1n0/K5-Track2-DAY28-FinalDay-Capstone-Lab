"""mcp-actions: hành động ghi có kiểm soát. Hiện chỉ có create_credit_request (idempotent)."""
import hashlib
import os
from typing import Any

import psycopg
from psycopg.rows import dict_row

from authz.mcpkit import Context, ToolFail, guarded, make_server

mcp = make_server("mcp-actions")

DSN = "postgresql://agent_app:{pw}@{host}:5432/capstone".format(
    pw=os.environ.get("APP_DB_PASSWORD", ""), host=os.environ.get("PG_HOST", "postgres"))
MAX_VND = 5_000_000_000


def request_id(key: str) -> str:
    """Công thức chung (docs/CONTRACTS.md mục 4): suy từ idempotency_key, không dùng sequence."""
    return "R-" + str(int(hashlib.sha256(key.encode()).hexdigest(), 16) % 100000000).zfill(8)


@mcp.tool()
@guarded("mcp-actions", "create_credit_request")
async def create_credit_request(account_id: str, requested_vnd: int, reason: str, idempotency_key: str,
                                ctx: Context = None) -> dict[str, Any]:
    """Tạo yêu cầu nâng hạn mức tín dụng cho một khách (GHI dữ liệu; chỉ gọi sau khi người dùng đã duyệt).

    Tham số: account_id (mã khách phải tồn tại), requested_vnd (số nguyên VND, 0 < số <= 5.000.000.000),
    reason (lý do, 1-500 ký tự), idempotency_key (8-80 ký tự, cùng ý định thì dùng cùng khóa để gọi lại an toàn).
    Gọi lại cùng khóa không tạo thêm dòng: trả cùng request_id với idempotent_replay=true; cùng khóa nhưng khác
    nội dung -> CONFLICT. Trả {request_id,status,created,idempotent_replay}. Quyền: analyst, admin
    (viewer bị từ chối).
    """
    if not isinstance(account_id, str) or not account_id.strip():
        raise ToolFail("INVALID", "account_id không được rỗng")
    if isinstance(requested_vnd, bool) or not isinstance(requested_vnd, int) or not 0 < requested_vnd <= MAX_VND:
        raise ToolFail("INVALID", f"requested_vnd phải là số nguyên trong khoảng (0, {MAX_VND:,}]")
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
        raise ToolFail("INVALID", "reason phải dài 1-500 ký tự")
    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 80:
        raise ToolFail("INVALID", "idempotency_key phải dài 8-80 ký tự")
    rid = request_id(idempotency_key)
    try:
        async with await psycopg.AsyncConnection.connect(DSN, row_factory=dict_row, connect_timeout=5) as c:
            cur = await c.execute("SELECT 1 FROM crm.accounts WHERE id = %s", [account_id])
            if await cur.fetchone() is None:
                raise ToolFail("NOT_FOUND", f"khách {account_id} không tồn tại")
            cur = await c.execute(
                "INSERT INTO erp.credit_requests (id, account_id, requested_vnd, reason, status, idempotency_key) "
                "VALUES (%s, %s, %s, %s, 'submitted', %s) ON CONFLICT (idempotency_key) DO NOTHING "
                "RETURNING id, status", [rid, account_id, requested_vnd, reason.strip(), idempotency_key])
            row = await cur.fetchone()
            if row is not None:
                return {"request_id": row["id"], "status": row["status"], "created": True,
                        "idempotent_replay": False}
            cur = await c.execute("SELECT id, status, account_id, requested_vnd FROM erp.credit_requests "
                                  "WHERE idempotency_key = %s", [idempotency_key])
            old = await cur.fetchone()
            if old is None:
                raise ToolFail("UNAVAILABLE", "xung đột ghi, thử lại")
            if old["account_id"] != account_id or old["requested_vnd"] != requested_vnd:
                raise ToolFail("CONFLICT", "idempotency_key đã dùng cho yêu cầu khác nội dung")
            return {"request_id": old["id"], "status": old["status"], "created": False, "idempotent_replay": True}
    except psycopg.Error as e:
        raise ToolFail("UNAVAILABLE", f"không ghi được Postgres ({type(e).__name__})") from None


app = mcp.streamable_http_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
