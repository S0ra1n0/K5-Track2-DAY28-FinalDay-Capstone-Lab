"""mcp-knowledge: tìm và đọc tài liệu chính sách. Lọc vai trò NGAY TRONG truy vấn Qdrant (filter.must)."""
import os
from typing import Any

import httpx

import authz
from authz.mcpkit import DENIED, Context, ToolFail, claims, guarded, make_server

mcp = make_server("mcp-knowledge")

QDRANT = os.environ.get("QDRANT_URL", "http://qdrant:6333").rstrip("/")
QDRANT_KEY = os.environ.get("QDRANT_API_KEY", "")
LITELLM = os.environ.get("LITELLM_URL", "http://litellm:4000").rstrip("/")
LITELLM_KEY = os.environ.get("LITELLM_KNOWLEDGE_KEY", "")
COLLECTION = os.environ.get("QDRANT_COLLECTION", "docs")
FIELDS = ["doc_id", "title", "category", "min_role", "content"]


async def _embed(text: str) -> list[float]:
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(f"{LITELLM}/v1/embeddings", json={"model": "embed", "input": [text]},
                             headers={"Authorization": f"Bearer {LITELLM_KEY}"})
        r.raise_for_status()
        return r.json()["data"][0]["embedding"]
    except (httpx.HTTPError, KeyError, ValueError):
        raise ToolFail("UNAVAILABLE", "dịch vụ embedding chưa sẵn sàng") from None


async def _qdrant(path: str, body: dict) -> list[dict]:
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(f"{QDRANT}/collections/{COLLECTION}/{path}", json=body, headers={"api-key": QDRANT_KEY})
    except httpx.HTTPError:
        raise ToolFail("UNAVAILABLE", "Qdrant chưa sẵn sàng") from None
    if r.status_code == 404:
        raise ToolFail("UNAVAILABLE", f"chưa có collection {COLLECTION} (pipeline tài liệu chưa chạy)")
    if r.status_code != 200:
        raise ToolFail("UNAVAILABLE", f"Qdrant trả HTTP {r.status_code}")
    res = r.json()["result"]
    return res["points"] if isinstance(res, dict) else res


def _role_filter(role: str) -> dict[str, Any]:
    return {"key": "min_role", "match": {"any": authz.allowed_min_roles(role)}}


@mcp.tool()
@guarded("mcp-knowledge", "search_documents")
async def search_documents(query: str, top_k: int = 4, category: str | None = None, ctx: Context = None) -> dict[str, Any]:
    """Tìm tài liệu chính sách/quy trình nội bộ theo ngữ nghĩa (tiếng Việt hoặc Anh).

    Dùng khi câu hỏi về quy định, hạn mức, quy trình, bảo mật... Tham số: query (câu hỏi, 1-1000 ký tự),
    top_k (1-10, mặc định 4), category tùy chọn (credit|order|data|ops|privacy|agent|vendor). Chỉ trả tài liệu
    có min_role không cao hơn vai trò của người gọi (lọc ngay trong truy vấn). Trả {hits:[{doc_id,title,
    category,min_role,score,snippet}]}; dùng get_document để đọc toàn văn. Quyền: viewer, analyst, admin, research.
    """
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
        raise ToolFail("INVALID", "query phải dài 1-1000 ký tự")
    if not isinstance(top_k, int) or not 1 <= top_k <= 10:
        raise ToolFail("INVALID", "top_k phải từ 1 đến 10")
    must = [_role_filter(claims()["role"])]
    if category:
        must.append({"key": "category", "match": {"value": category}})
    vec = await _embed(query.strip())
    # Qdrant API mới: /points/query; trả {"points":[{id,score,payload}]}
    pts = await _qdrant("points/query", {"query": vec, "limit": top_k, "with_payload": FIELDS,
                                         "filter": {"must": must}})
    hits = []
    for p in pts:
        pl = p.get("payload") or {}
        hits.append({"doc_id": pl.get("doc_id"), "title": pl.get("title"), "category": pl.get("category"),
                     "min_role": pl.get("min_role"), "score": round(p.get("score", 0.0), 4),
                     "snippet": (pl.get("content") or "")[:240]})
    return {"hits": hits}


@mcp.tool()
@guarded("mcp-knowledge", "get_document")
async def get_document(doc_id: str, ctx: Context = None) -> dict[str, Any]:
    """Đọc toàn văn một tài liệu theo mã (doc_id, dạng DOC-XXX-NN, lấy từ search_documents).

    Trả {doc_id,title,category,min_role,content}. Lỗi FORBIDDEN nếu tài liệu có min_role cao hơn vai trò của
    người gọi; NOT_FOUND nếu không có. Quyền: viewer, analyst, admin, research (kèm giới hạn min_role).
    """
    if not isinstance(doc_id, str) or not 1 <= len(doc_id) <= 64:
        raise ToolFail("INVALID", "doc_id phải dài 1-64 ký tự")
    role = claims()["role"]
    doc_match = {"key": "doc_id", "match": {"value": doc_id}}
    pts = await _qdrant("points/scroll", {"limit": 1, "with_payload": FIELDS, "with_vector": False,
                                          "filter": {"must": [doc_match, _role_filter(role)]}})
    if pts:
        pl = pts[0]["payload"]
        return {k: pl.get(k) for k in FIELDS}
    # Chỉ để phân biệt thông điệp lỗi: không trả nội dung
    exists = await _qdrant("points/scroll", {"limit": 1, "with_payload": ["min_role"], "with_vector": False,
                                             "filter": {"must": [doc_match]}})
    if exists:
        DENIED.labels("get_document", role).inc()
        raise ToolFail("FORBIDDEN", f"vai trò {role} không đủ quyền đọc tài liệu {doc_id}")
    raise ToolFail("NOT_FOUND", f"không có tài liệu {doc_id}")


app = mcp.streamable_http_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
