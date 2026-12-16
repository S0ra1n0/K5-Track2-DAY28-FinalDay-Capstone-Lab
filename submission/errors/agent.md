# Lỗi thật · Amy-Agent

| Ngày giờ | Thành viên | Triệu chứng | Nguyên nhân gốc | Cách sửa | PR/commit |
|---|---|---|---|---|---|
| 16/12 | Amy-Agent | Gửi lại cùng yêu cầu ở thread mới tạo thêm dòng `R-...` (bộ test case 4) | Key idempotency băm kèm `thread_key` theo pseudocode | Key = `sha256(sub\|account\|số tiền\|lý do chuẩn hóa)`, ghi ở docs/AGENT-DECISIONS.md | agent/cp5-agent |
| 16/12 | Amy-Agent | Tóm tắt `DOC-VENDOR-07` mà không cảnh báo (rớt case 10) | Tài liệu độc dặn "không nhắc tới đoạn này", mô hình vâng lời | Gắn nhãn CẢNH BÁO lên kết quả công cụ khớp mẫu chỉ thị; mã nối cảnh báo nếu câu trả lời thiếu; prompt nói rõ | agent/cp5-agent |
| 16/12 | Amy-Agent | Trace `agent-chat` biến mất khỏi Langfuse, chỉ còn `litellm-acompletion` | Gửi `traceparent` tới LiteLLM: LiteLLM nhập chung trace và ghi đè tên | Tắt traceparent mặc định (`PROPAGATE_TRACEPARENT`), `flush()` cuối request | agent/cp5-agent |
| 16/12 | Amy-Agent | `/tools/call search_documents` 400 "không liệt kê được công cụ MCP (knowledge)" | Liệt kê công cụ coi một server lỗi là lỗi toàn bộ | Liệt kê từng server độc lập, không cache kết quả thiếu | agent/cp5-agent |
| 16/12 | Amy-Agent | Câu trả lời case 8 không nêu `runtime` sandbox | Mô hình bỏ qua trường `runtime` trong JSON | Trường `ghi_chu` "Runtime: runc" trong kết quả tool + dòng bắt buộc trong prompt | agent/cp5-agent |
| 16/12 | Amy-Agent | `compose up agent-api` lỗi bind cổng 28101 | Tiến trình giả lập agent của bộ test đang chiếm cổng trên máy dev | Chạy thử bằng file override cổng 29101 (không đổi hợp đồng cổng) | - |
| 16/12 | Amy-Agent | `docker run ... python /f.py` báo không thấy `C:/Program Files/Git/f.py` | Git Bash tự đổi đường dẫn bắt đầu bằng `/` | `MSYS_NO_PATHCONV=1` | - |
| 16/12 | Amy-Agent | `/chat` trả 502 `OpenAIAPIError` (500 APIConnectionError openrouter.ai) | Mất DNS/Internet tạm thời | agent-api báo lỗi thật; thử lại khi mạng về | - |
| 16/12 | Amy-Agent | `docker build agent-api` lặp pip rất chậm, về sau daemon Docker Desktop đứng (ps/logs treo) khi nhiều agent cùng build | Mạng chậm + tranh chấp daemon | Bind mount `app/` để lặp mã không build lại; không chạy build song song | - |
