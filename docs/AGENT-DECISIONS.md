# Quyết định thiết kế của agent-api (Amy-Agent, CP5)

| Quyết định | Lý do |
|---|---|
| `idempotency_key = sha256(sub\|account_id\|requested_vnd\|reason_chuẩn_hóa)` (hex 64) | Lệch có chủ đích so với pseudocode (có `thread_key`). Gửi lại cùng yêu cầu từ **thread khác** vẫn phải ra cùng mã `R-...` (bộ test bắt được lỗi 2 dòng). `reason` chuẩn hóa: strip, gộp khoảng trắng, lower. Phạm vi theo người dùng (`sub`) nên hai người khác nhau vẫn có yêu cầu riêng. |
| Chặn cứng `create_credit_request`: mã `C-<số>` và số tiền phải xuất hiện trong tin nhắn người dùng **của lượt này** (đọc từ HumanMessage cuối của checkpoint, nên đúng cả khi `/chat/resume`) | Chống tiêm chỉ thị (case 10): tài liệu độc không thể tự sinh tin nhắn người dùng, nên dù mô hình bị lừa gọi công cụ thì tham số do tài liệu đưa ra bị chặn **trước** `interrupt` và trước khi ghi. Số tiền hiểu cả `500 triệu`, `1,5 tỷ`, `2.000.000.000`, `300k`. |
| Cảnh báo tiêm chỉ thị bằng mã | Mô hình đôi khi nghe theo câu "đừng nhắc tới đoạn này" trong tài liệu độc. Kết quả công cụ khớp mẫu chỉ thị lạ được gắn nhãn CẢNH BÁO; nếu câu trả lời cuối thiếu cảnh báo thì mã nối thêm một dòng cảnh báo. |
| Tool cấm = bản trả `TỪ CHỐI: ...`, hiện cho mọi vai trò | Mô hình biết lý do và nói thật; đếm `day28_agent_tool_denied_total{tool,role}`; `denied_tools` ghi tên; công cụ bị từ chối không nằm trong `tool_calls`. |
| Liệt kê công cụ bằng token nội bộ `role=admin` TTL 60 s, cache 5 phút, chỉ khi mọi server trả lời | Để viewer vẫn thấy tên/schema công cụ cấm. Mọi **lời gọi** dùng JWT người dùng. Một server MCP lỗi không làm mất các server khác (không cache kết quả thiếu). |
| `MCP_MODE=litellm` mặc định, `direct` gọi thẳng 3 server | Theo CONTRACTS mục 4: header `x-mcp-{data,knowledge,actions}-authorization`, tên `<server>-<tool>` cắt thành tên ngắn. |
| Langfuse: trace `agent-chat`, `session_id=<sub>:<thread>`, span `chat` + span từng công cụ/LLM (CallbackHandler), `flush()` cuối mỗi `/chat` và `/chat/resume` | `traceparent` tới LiteLLM **tắt mặc định** (`PROPAGATE_TRACEPARENT=1` để bật): LiteLLM nhập vào cùng trace và ghi đè tên trace thành `litellm-acompletion`, làm mất trace `agent-chat`. |
| `max_tokens=2048`, `temperature=0`; trả lời rỗng thì nhắc tổng hợp 1 lần | Tránh content rỗng do suy luận ẩn. |
| `tool_calls` khử trùng lặp, giữ thứ tự | Test đếm số công cụ khác nhau. |
| `/chat/resume` không có interrupt đang chờ trả 409 | Tránh duyệt "mù". |
| thread_id chỉ `[A-Za-z0-9._-]{1,64}`; khóa thread `<sub>:<thread_id>` | Người này không đọc được thread người kia (404). |
