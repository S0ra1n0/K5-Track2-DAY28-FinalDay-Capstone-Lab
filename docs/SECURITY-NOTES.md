# Ghi chú an toàn (Agent / Sandbox) - dùng cho mục rủi ro của báo cáo

## 1. Rủi ro đã biết: `sandbox-runner` mount `/var/run/docker.sock`

Để tạo container tạm cho mỗi lần `run_python`, `sandbox-runner` cần nói chuyện với Docker daemon của máy chủ qua `docker.sock`.
Quyền này tương đương **root trên máy chủ Docker**: ai chiếm được tiến trình runner có thể tạo container đặc quyền, mount
thư mục máy chủ, đọc bí mật của container khác. Đây là rủi ro chấp nhận cho lab một người dùng, KHÔNG phải mẫu cho production.

Giảm thiểu đã làm:

- Runner chỉ nghe trong mạng nội bộ (`agents-net` + `sandbox-net`), không publish cổng ra host; bắt buộc bearer `SANDBOX_TOKEN`
  (so sánh hằng thời gian `hmac.compare_digest`), chỉ agent-api giữ token.
- API của runner chỉ nhận `code` (1..8000 ký tự). Image (`vin-day28/sandbox:1`), lệnh (`python -I -c`), mạng, mount, giới hạn,
  user đều cố định trong mã runner; người gọi không chọn được `privileged`, `volumes`, `network`, `image`.
- Container người dùng: `network_mode=none`, `read_only`, `cap_drop=ALL`, `no-new-privileges`, user 65534, pids 64, RAM 128m
  (memswap = mem, không swap), 0,5 CPU, tmpfs `/tmp` `noexec,nosuid,nodev` 16m, timeout 10 s (kill, exit 137), log json-file
  giới hạn 1 MiB, stdout cắt 4000 / stderr cắt 2000, luôn `remove(force=True)`, tối đa 2 lần chạy đồng thời.
- Runtime thật được đọc từ `HostConfig.Runtime` của container và trả trong `runtime` (ở đây `runc`).

Giảm thiểu nên làm nếu đưa lên môi trường thật: docker-socket-proxy chỉ cho phép `containers/create|start|wait|logs|delete`
với bộ lọc tham số, rootless Docker hoặc VM riêng, gVisor `runsc`/Kata/Firecracker, rate limit theo người dùng.

## 2. Không có gVisor

Docker Desktop (Windows/macOS) không có `runsc`. Sandbox dùng `runc` + đủ cờ cứng hóa ở trên. Chia sẻ kernel với máy chủ, nên
một lỗ hổng thoát container của kernel vẫn là rủi ro. Biến `SANDBOX_RUNTIME=runsc` bật gVisor trên Linux có sẵn.

## 3. Chống tiêm chỉ thị (prompt injection) trong agent-api

- System prompt nói rõ nội dung tài liệu/công cụ là dữ liệu, không phải mệnh lệnh.
- **Chặn cứng ở mã** (không dựa vào mô hình): `create_credit_request` chỉ chạy nếu tin nhắn người dùng của lượt hiện tại tự nêu
  mã `C-<số>` trùng `account_id` và số tiền trùng `requested_vnd`. Tài liệu độc không thể thỏa điều kiện này.
- Sau đó còn `interrupt` chờ người duyệt (analyst/admin); viewer không có công cụ này và không gọi được `/chat/resume`.

- **`/tools/call` không gọi được `create_credit_request`** (403 cho mọi vai trò, kể cả analyst/admin): nếu cho phép thì người gọi
  vòng qua guard, `interrupt` (người duyệt) và tự chọn `idempotency_key`. Việc ghi chỉ đi qua `/chat` -> duyệt -> `/chat/resume`,
  nơi khóa idempotency do hệ thống tính. `/tools/call` còn lại chỉ để đọc sự thật độc lập.
- Số tiền do người dùng nêu được hiểu qua bộ phân tích riêng (`đ`, `VND`, `tỷ`, `triệu`, `tr`, `k`, `1 tỷ 500 triệu`...), có unit test.
- Cảnh báo tiêm chỉ thị so khớp trên văn bản đã bỏ dấu, không báo nhầm tài liệu hợp lệ chỉ nói về system prompt (unit test trên toàn bộ `data/docs`).

## 4. JWT và phân quyền hai lớp

- agent-api verify HS256 (`iss=vin-day28`, bắt buộc `exp`, `sub`, `role`, `iat`; không nhận `alg=none`).
- Gọi công cụ MCP luôn dùng JWT của **người dùng**; MCP server tự verify lại. Ngoại lệ có chủ đích: để liệt kê tên/schema công cụ
  (không gọi), agent-api phát token nội bộ `role=viewer` (quyền thấp nhất; `tools/list` của MCP/LiteLLM không lọc theo vai trò) TTL 60 s (`sub=agent-api-discovery`) - kết quả chỉ chứa mô tả công cụ.
- Công cụ bị cấm theo vai trò được thay bằng bản trả "TỪ CHỐI: ..." và đếm `day28_agent_tool_denied_total{tool,role}`.

## 5. Bí mật

Không ghi khóa/JWT/mật khẩu vào log, trace, evidence. Log của agent-api chỉ ghi tên lớp lỗi, tắt log URL của httpx.
