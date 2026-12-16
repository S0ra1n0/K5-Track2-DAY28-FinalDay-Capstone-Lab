# Hợp đồng giữa các service (CP2–CP6)

Bổ sung cho `docs/API-SPEC.md` (đề) những chi tiết đề để nhóm tự chọn, để 5 thành viên làm **song song** mà ghép được. Đổi gì ở đây phải báo điều phối và cập nhật file này trong cùng PR.

## 1. Host, cổng, đường dẫn

Mọi service **tự build** nghe cổng **8000 trong container**, `GET /health` → `{"status":"ok"}`, `GET /metrics` (Prometheus). Cổng host theo `docs/TEAM-WORKFLOW.md` mục 2.

| Service (tên DNS trong compose) | URL nội bộ | Ghi chú |
|---|---|---|
| postgres | `postgres:5432` | DB/vai trò: `docs/DATA-DECISIONS.md` |
| kafka | `kafka:9092` (listener nội bộ) | topic `vin.crm.accounts`, `vin.erp.orders`, `vin.erp.credit_requests` |
| connect | `http://connect:8083` | connector `vin-postgres-cdc` |
| minio | `http://minio:9000` | bucket `lake`, `artifacts`, `langfuse` |
| qdrant | `http://qdrant:6333` | header `api-key: $QDRANT_API_KEY`, collection `docs` |
| litellm | `http://litellm:4000` | alias `llm`, `embed`; MCP gateway `/mcp` |
| pipeline | `http://pipeline:8000` | bearer `PIPELINE_TOKEN` (trừ `/health`, `/metrics`) |
| mcp-data / mcp-knowledge / mcp-actions | `http://mcp-data:8000/mcp` … | streamable HTTP, bearer = **JWT người dùng** |
| research-agent | `http://research-agent:8000` | card `/.well-known/agent-card.json` công khai; JSON-RPC `POST /` bearer `A2A_TOKEN` |
| sandbox-runner | `http://sandbox-runner:8000` | `POST /run`, `GET /probe`, bearer `SANDBOX_TOKEN` |
| agent-api | `http://agent-api:8000` | host `127.0.0.1:28101` |
| langfuse-web | `http://langfuse-web:3000` | `LANGFUSE_HOST` |

## 2. JWT (mọi service tự verify)

HS256 với `JWT_SECRET`, `iss="vin-day28"`, claims bắt buộc `sub`, `role`, `iat`, `exp`; không nhận `alg=none`; role ∈ {`viewer`,`analyst`,`admin`,`research`}. Người dùng đăng nhập: `analyst` / `ANALYST_PASSWORD`, `viewer` / `VIEWER_PASSWORD` (từ `.env`), TTL 3600 s. research-agent tự phát token `sub="research-agent"`, `role="research"`, TTL 120 s. Ma trận quyền: bảng trong `docs/API-SPEC.md` (một nguồn duy nhất: `libs/authz` của Gateway; service Python khác được tự cài lại nhưng phải khớp bảng).

## 3. Pipeline API (Data → mcp-data, bộ test)

- `GET /publication` → `{"gold_version": int, "published_at": iso8601, "cdc_delay_seconds": float}` (phiên bản Gold **đã công bố**).
- `GET /facts/{account_id}` → `{"gold_version": int, "account_id", "display_name", "region", "segment", "status", "credit_vnd", "confirmed_order_count", "confirmed_total_vnd", "open_request_count"}`; không có → 404.
- `GET /gold/region_summary` → `{"gold_version": int, "rows": [{"region", "account_count", "total_credit_vnd", "confirmed_total_vnd", "open_request_count"}]}`.
- `GET /tables` → `{"tables": [{"name", "version", "rows"}]}` · `GET /lineage/events?limit=N` → `{"events": [OpenLineage RunEvent…]}`.
- `POST /steps/{step}` body `{"airflow_run_id": str}` → `{"step", "changed": bool, …}`; vi phạm contract → **422** `{"message", "failed": [...]}`.
- Định nghĩa: `confirmed_*` = đơn `confirmed` + `paid`; `open_request_count` = yêu cầu `submitted`.

## 4. MCP tool (Gateway → Agent, bộ test)

Tên tool đúng `docs/API-SPEC.md`. Kết quả là JSON object:

| Tool | Kết quả |
|---|---|
| `describe_dataset(name?)` | `{"datasets": [{"name", "description", "columns": [...]}]}` |
| `read_crm(...)` | `{"rows": [{"id","display_name","region","segment","status","credit_vnd","updated_at"}], "count"}` |
| `read_erp(account_id?, kind, status?, limit?)` | `{"kind", "rows": [...], "count"}` |
| `query_gold(view, account_id?)` | `{"gold_version", "view", "rows": [...]}` (dạng của pipeline mục 3) |
| `get_lineage(limit)` | `{"events": [{"job","eventType","eventTime","rowCount"}]}` |
| `search_documents(query, top_k, category?)` | `{"hits": [{"doc_id","title","category","min_role","score","snippet"}]}` |
| `get_document(doc_id)` | `{"doc_id","title","category","min_role","content"}`; không đủ quyền / không có → lỗi |
| `create_credit_request(account_id, requested_vnd, reason, idempotency_key)` | `{"request_id","status","created","idempotent_replay"}` |

Từ chối theo vai trò: tool trả lỗi MCP có thông điệp bắt đầu bằng `FORBIDDEN:` (và đếm metric). `request_id` = `"R-" + str(int(sha256(idempotency_key.encode()).hexdigest(), 16) % 100000000).zfill(8)`, không dùng sequence. Bộ sinh dữ liệu dùng **cùng công thức** cho các yêu cầu mẫu (key mẫu dạng `seed-<số>`).

**Qua LiteLLM `/mcp`**: tên server trong LiteLLM là `data`, `knowledge`, `actions`; Gateway ghi rõ dưới đây URL, header chuyển tiếp JWT và dạng tên tool LiteLLM trả về (`<server>-<tool>`) khi xong CP4. agent-api phải cấu hình được `MCP_MODE=litellm|direct` (direct = gọi thẳng 3 URL ở mục 1, cùng header `Authorization: Bearer <JWT>`), mặc định `litellm`; `tool_calls` luôn trả **tên ngắn**.

**Đã kiểm thật (CP4, `evidence/cp4-mcp-a2a.txt`):**

- URL: `http://litellm:4000/mcp` (từ host: `http://127.0.0.1:28108/mcp`), streamable HTTP (MCP SDK `streamablehttp_client`). Stateless: không cần giữ session.
- `Authorization: Bearer <LITELLM_AGENT_KEY>`: virtual key của agent-api (đã được cấp `object_permission.mcp_servers = [data, knowledge, actions]` bởi `litellm-keys`; key khác gọi `/mcp` sẽ nhận 403).
- JWT người dùng chuyển tiếp bằng **3 header** `x-mcp-data-authorization`, `x-mcp-knowledge-authorization`, `x-mcp-actions-authorization`, mỗi giá trị đầy đủ `Bearer <JWT>` (LiteLLM đổi thành `Authorization` tới đúng server). Gửi cả 3 cùng một JWT.
- Tên tool LiteLLM trả về: `<server>-<tool>` (dấu gạch ngang): `data-describe_dataset`, `data-read_crm`, `data-read_erp`, `data-query_gold`, `data-get_lineage`, `knowledge-search_documents`, `knowledge-get_document`, `actions-create_credit_request`. Phải cắt tiền tố khi báo `tool_calls` (tên ngắn).
- `tools/list` qua LiteLLM luôn liệt kê đủ 8 tool (không lọc theo vai trò); quyền do từng MCP server quyết khi gọi.
- Kết quả: `result.structuredContent` là JSON object đúng bảng trên (bản text trong `content[0].text` giống nhau). Lỗi: `result.isError = true`, `content[0].text` bắt đầu bằng `FORBIDDEN:` / `UNAUTHORIZED:` / `INVALID:` / `NOT_FOUND:` / `CONFLICT:` / `UNAVAILABLE:` (qua LiteLLM giữ nguyên thông điệp), `structuredContent = {"error": "<cùng văn bản>"}`.
- `query_gold` view `account_facts`: mọi hàng cùng trường `account_id, display_name, region, segment, credit_vnd, confirmed_order_count, confirmed_total_vnd, open_request_count` (không có `status`; `gold_version` ở cấp ngoài). `account_id` phải dạng `C-<số>` (sai -> `INVALID:`); khách không có trong Gold -> `NOT_FOUND: không có <id> trong Gold phiên bản N`.
- Gọi trực tiếp (`MCP_MODE=direct`): `http://mcp-data:8000/mcp`, `http://mcp-knowledge:8000/mcp`, `http://mcp-actions:8000/mcp`, header `Authorization: Bearer <JWT>`; tên tool ngắn.
- Khóa LiteLLM đã đăng ký (`litellm-keys`): `LITELLM_AGENT_KEY` 1.0 USD, `LITELLM_RESEARCH_KEY` 0.5, `LITELLM_PIPELINE_KEY` 0.1 (chỉ `embed`), `LITELLM_KNOWLEDGE_KEY` 0.2 (chỉ `embed`, mcp-knowledge).
- Metric MCP: `day28_mcp_tool_calls_total{server,tool,outcome}`, `day28_mcp_tool_seconds`, `day28_agent_tool_denied_total{tool,role}` (mỗi MCP server tự đếm các lần từ chối của nó).
- research-agent (A2A): `message/send` với `configuration.blocking=true` trả Task có `artifacts` tên `answer` (văn bản) và `sources` (văn bản JSON, danh sách doc_id); thất bại -> `status.state = "failed"` kèm thông điệp.

## 5. Tài liệu chính sách và Qdrant

Embed: `POST http://litellm:4000/v1/embeddings` model `embed`. Pipeline dùng virtual key `LITELLM_PIPELINE_KEY` (Data thêm vào `.env.example` với `# gen:prefix=sk-`; Gateway đăng ký trong `litellm-keys`, ngân sách 0.1 USD); mcp-knowledge dùng key do Gateway chọn.

- Nguồn: `data/docs/*.json`, mỗi file một tài liệu `{"id","title","category","min_role","content"}`.
- Qdrant collection `docs`: vector 384, cosine; payload `doc_id, title, category, min_role, content`; point id = UUID5(namespace URL, doc_id); payload index `doc_id`, `category`, `min_role`. Lọc vai trò bằng `filter.must: min_role ∈ allowed(role)` (viewer→[viewer]; analyst→[viewer, analyst]; admin/research→ cả 3; research chỉ đọc tài liệu).

## 6. Dữ liệu nguồn

**Kafka/Debezium**: connector `vin-postgres-cdc`, plugin `pgoutput`, `publication.name=day28_publication`, `publication.autocreate.mode=disabled`, `topic.prefix=vin`, `snapshot.mode=initial`, key/value `org.apache.kafka.connect.json.JsonConverter` với `schemas.enable=false`, `tombstones.on.delete=true`. Message: key `{"id": "..."}`; value là envelope Debezium `{"before", "after", "source": {"ts_ms", …}, "op": "r|c|u|d", "ts_ms"}`; xóa sinh thêm tombstone (value null). Bronze lưu `topic, offset_id (= partition*10^12 + offset), key_id, op, after_json, source_ms`.

Bộ sinh `data/generate.py`, seed `DATA_SEED` (mặc định 28), in sha256 của từng bảng; nạp vào Postgres `capstone` bằng vai trò admin (job một lần `data-seed`, idempotent: bỏ qua nếu bảng đã có dữ liệu). Bộ test **không** được biết trước ID: tự chọn khách bằng `/tools/call read_crm` hoặc SQL.

## 7. agent-api (Agent → bộ test, Observability)

Đúng `docs/API-SPEC.md`. Thêm: `/tools/call` gọi tool **với JWT của người gọi** (để bộ test đọc sự thật), gồm cả `run_python`, `ask_research_agent`; thiếu quyền → 403, tool lạ → 404. LLM qua `http://litellm:4000` với `LITELLM_AGENT_KEY`, model `llm`. Checkpoint: `postgresql://agent_state:$AGENT_DB_PASSWORD@postgres:5432/agent`. Langfuse: trace `agent-chat`, `session_id = "<sub>:<thread_id>"`, span `chat` + mỗi tool; thiếu Langfuse không được làm hỏng `/chat`.

## 8. Metrics bắt buộc

Tên cố định trong `docs/API-SPEC.md` mục Metrics. Prometheus scrape `/metrics` của mọi service tự build, `litellm:4000/metrics/` (có `/`), `qdrant:6333/metrics` (cần `api-key`).
