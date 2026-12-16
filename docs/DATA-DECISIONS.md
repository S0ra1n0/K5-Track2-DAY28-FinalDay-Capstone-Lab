# Quyết định về dữ liệu (Amy-Data)

File này ghi các quyết định của phần Data. Bổ sung thêm theo từng chặng (CP2: bộ sinh, CDC; CP3: contract, Gold, Qdrant).

## 1. Định nghĩa `confirmed_order_count` / `confirmed_total_vnd`

- `confirmed_order_count` = số đơn `erp.orders` có `status IN ('confirmed','paid')` của khách.
- `confirmed_total_vnd` = tổng `amount_vnd` của chính các đơn đó.
- Lý do: đơn đã thanh toán (`paid`) cũng đã đi qua bước xác nhận, nên không được tụt khỏi tổng khi chuyển trạng thái. Đơn `draft` không tính.
- Áp dụng nhất quán ở: Gold `account_facts` (DuckDB), `serving.account_features`, tool `query_gold`/`read_erp` và câu trả lời của agent. Test chấp nhận so với SQL trực tiếp trên Silver theo đúng định nghĩa này.
- `open_request_count` = số yêu cầu `erp.credit_requests` có `status = 'submitted'`.

## 2. Postgres: vai trò và quyền

Một instance `pgvector/pgvector:pg16`, `wal_level=logical`, `max_replication_slots=10`, `max_wal_senders=10`. DB mặc định `capstone` (do `POSTGRES_DB`), các DB `airflow`, `litellm`, `langfuse`, `agent` tạo bởi `infra/postgres/10-roles-databases.sh`. Mật khẩu đọc từ `.env` qua biến môi trường của container, không nằm trong file nào của repo.

| Vai trò | Thuộc DB | Quyền |
|---|---|---|
| `postgres` | tất cả | superuser, chỉ để init/quản trị; không service nào dùng |
| `cdc` | `capstone` | `LOGIN REPLICATION`; `SELECT` trên `crm.*`, `erp.*` (kể cả bảng tạo sau); không đọc/ghi `serving` |
| `ingest` | `capstone` | `SELECT/INSERT/UPDATE/DELETE/TRUNCATE` trên `serving.*` (pipeline `publish`); không đụng `crm`, `erp` |
| `agent_app` | `capstone` | `SELECT` trên `crm`, `erp`, `serving`; **chỉ `INSERT`** trên `erp.credit_requests` + `USAGE` sequence `erp.credit_request_seq`. Không UPDATE/DELETE, không ghi `crm.accounts`, `erp.orders` |
| `airflow` | chủ DB `airflow` | owner |
| `litellm` | chủ DB `litellm` | owner |
| `langfuse` | chủ DB `langfuse` | owner |
| `agent_state` | chủ DB `agent` | owner (LangGraph checkpoint) |

- `PUBLIC` bị thu hồi `CONNECT` trên cả 5 DB: mỗi vai trò chỉ vào DB của mình (kèm `cdc`, `ingest`, `agent_app` vào `capstone`). Schema `public` cũng bị thu hồi quyền của `PUBLIC`.
- Không vai trò nào (trừ `postgres`) là superuser, `CREATEDB` hay `CREATEROLE`.
- Chuỗi kết nối gợi ý (host `postgres`, cổng 5432, mạng `core-net` hoặc `agents-net`):
  `postgresql://<vai-trò>:<mật-khẩu-trong-.env>@postgres:5432/<db>`, ví dụ LiteLLM dùng `litellm` / `LITELLM_DB_PASSWORD` / DB `litellm`.
- Script init chỉ chạy khi volume `postgres-data` rỗng. Đổi schema/vai trò về sau = viết migration hoặc xóa volume `vin-day28_postgres-data` rồi `up` lại.

## 3. Schema nguồn

- Ràng buộc đúng `docs/DATA-SPEC.md`: CHECK `status`/`segment`, `credit_vnd >= 0`, `amount_vnd >= 0`, `requested_vnd > 0`, FK `account_id`, `idempotency_key UNIQUE`, `updated_at`.
- **Không có CHECK trần hạn mức theo phân khúc trong DB.** Trần (sme 400 tr, mid 2 tỷ, enterprise 10 tỷ) do data contract ở pipeline kiểm, để giảng viên ghi được dòng vượt trần vào nguồn và thấy contract fail + quarantine.
- FK `ON DELETE CASCADE` từ `erp.orders` và `erp.credit_requests` sang `crm.accounts`: xóa một khách không vướng FK; CDC phát `op=d` cho cả đơn/yêu cầu của khách đó, Silver/Gold gỡ theo.
- `updated_at` được trigger `BEFORE UPDATE` tự đặt `now()`.
- `REPLICA IDENTITY FULL` cho cả 3 bảng: sự kiện delete/update mang đủ bản ghi cũ.
- `erp.credit_requests.id` mặc định `'R-' || nextval('erp.credit_request_seq')`. Bộ sinh dữ liệu (CP2) nạp id tường minh nên **phải `setval` sequence vượt max hiện có**.
- Publication `day28_publication` (3 bảng) tạo sẵn trong init. Debezium đăng ký với `publication.autocreate.mode=disabled` (vai trò `cdc` không sở hữu bảng nên không tự tạo được) và `table.include.list` phải liệt kê 3 bảng; bảng mới cần cả hai nơi.
- `serving.account_features(account_id PK, display_name, region, segment, credit_vnd, confirmed_order_count, confirmed_total_vnd, open_request_count, gold_version, published_at)`, không FK về `crm.accounts` (Gold là bản đã công bố, khách bị xóa được gỡ khi công bố).

## 4. Qdrant

- `qdrant/qdrant:v1.20.3`, `QDRANT__SERVICE__API_KEY=${QDRANT_API_KEY}`, cổng `127.0.0.1:28107->6333`, volume `qdrant-data`, mạng `core-net` + `agents-net`, `mem_limit: 1g`.
- Healthcheck: image không có `curl`/`wget` nhưng **có `bash`**. Dùng `bash -c` mở `/dev/tcp/127.0.0.1/6333`, gửi `GET /readyz` và đòi dòng trạng thái `200`. `/readyz` không cần `api-key` (đã kiểm: `/collections` không key -> 401, `/readyz` -> 200). Nhờ vậy `docker compose ps` báo `healthy` thật, `make status`/wait-ready không phải chấp nhận "running".
- Vẫn nên kiểm từ ngoài trong `make verify`: `GET /collections` không key phải 401, có key phải 200.

## 5. CP2: bộ sinh, nạp dữ liệu, CDC

- `data/generate.py` (stdlib, `random.Random(DATA_SEED)`, mặc định 28; mốc thời gian cố định 2026-12-10 nên không phụ thuộc đồng hồ) sinh 240 công ty (`C-1001..C-1240`, 8 vùng, sme 60% / mid 28% / enterprise 12%), 2400 đơn (`O-100001..`), 320 yêu cầu (`idempotency_key = seed-<1..320>`, id theo công thức `request_id` ở `docs/CONTRACTS.md`). Tiền là bội của 1.000.000. `credit_vnd` nằm trong trần phân khúc (có ~4% khách đúng bằng trần); `requested_vnd` chọn sao cho `requested_vnd` ≤ 20% hạn mức hiện tại và `credit_vnd + requested_vnd` vẫn ≤ trần. Seed 28 (requested_vnd tối đa 20% hạn mức): sha256 từng bảng in ra mỗi lần chạy, `evidence/cp2-cdc.txt`.
- Job `data-seed` (image `data/Dockerfile`, `psycopg`) nạp bằng `COPY` qua vai trò `postgres` trong một transaction; idempotent: bỏ qua nếu `crm.accounts` đã có dòng; sau đó `setval('erp.credit_request_seq', max số của id)`.
- Kafka KRaft 1 node (`kafka:9092`, không publish cổng), Debezium Connect `3.2.0.Final` (`127.0.0.1:28115`). `register-cdc` PUT `infra/connect/vin-postgres-cdc.json` (mật khẩu `cdc` thay vào lúc chạy, không nằm trong git). Topic 1 partition (offset = thứ tự duy nhất), `heartbeat.interval.ms=10000` để slot không phình khi bảng im lặng.
- Muốn tiêm CDC thử: `UPDATE`/`DELETE` bằng vai trò `postgres` trong DB `capstone`; sự kiện hiện trên `vin.<schema>.<bảng>` sau chưa đến 1 giây.
