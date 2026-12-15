# Đội làm capstone: 1 người + 5 subagent AI

Nhóm có **một thành viên là người** (Nguyễn Lê Đăng Khoa, Lead) và **năm thành viên là subagent AI** chạy trong Claude Code. Mỗi subagent có một vai cố định theo [TEAM.md](../TEAM.md), một vùng mã nguồn riêng, một danh tính commit riêng (đuôi `(AI)`) và review chéo PR của nhau. Phiên Claude chính làm **điều phối**: chia việc, gọi subagent, theo dõi checkpoint. **Chỉ Khoa merge PR vào `main`.**

Ảnh đại diện là nhân vật pixel **Amy** trong mod "Savvy Progress" (bảng Agents của Claude Code). Mỗi vai mặc một bộ trang phục riêng, khai báo ở dòng `<!-- savvy-costume: … -->` cuối file agent.

## Thành viên

| | Thành viên | Vai | Phụ trách chính | Trang phục | Định nghĩa |
|---|---|---|---|---|---|
| | **Nguyễn Lê Đăng Khoa** (người) | Lead · Tích hợp/Báo cáo | Quyết định thiết kế, duyệt và merge PR vào `main`, máy tích hợp chạy đủ 22 container, demo, `REPORT.md` | | |
| <img src="team/amy-lead.png" width="64"> | **Claude** (phiên chính) | Điều phối | Chia việc theo checkpoint, gọi subagent, nhắc luật, giữ tiến độ. Không phải thành viên nhóm, không commit mã dịch vụ | `fable` · phi hành gia | |
| <img src="team/amy-platform.png" width="64"> | **Amy-Platform** | Platform | Compose (include 4 file), mạng, volume, healthcheck, MinIO, `Makefile`, `init-env`, chờ sẵn sàng, README nhóm | `ops` · mũ phi công + tên lửa | [amy-platform.md](../.claude/agents/amy-platform.md) |
| <img src="team/amy-data.png" width="64"> | **Amy-Data** | Data | Postgres, bộ sinh dữ liệu + tài liệu, Kafka/Debezium, pipeline Bronze→Silver→contract→Gold→publish, Airflow, lineage, Qdrant | `data` · mũ lưỡi trai + đĩa dữ liệu | [amy-data.md](../.claude/agents/amy-data.md) |
| <img src="team/amy-gateway.png" width="64"> | **Amy-Gateway** | Gateway/Tools + soát an toàn | vLLM embedding, LiteLLM, JWT/RBAC, 3 MCP server, research-agent (A2A); review an toàn PR của Agent | `guard` · hiệp sĩ + khiên | [amy-gateway.md](../.claude/agents/amy-gateway.md) |
| <img src="team/amy-agent.png" width="64"> | **Amy-Agent** | Agent | agent-api, bộ nhớ hội thoại, duyệt người + idempotency, system prompt, sandbox-runner | `light` · tay đua + cờ | [amy-agent.md](../.claude/agents/amy-agent.md) |
| <img src="team/amy-observability.png" width="64"> | **Amy-Observability** | Observability + bộ test | Prometheus + SLO, Grafana, Langfuse, `traceparent`, `make test` / `make verify` | `perf` · băng đô + đồng hồ bấm giờ | [amy-observability.md](../.claude/agents/amy-observability.md) |

## Cách làm việc chung

Chi tiết trong [docs/TEAM-WORKFLOW.md](../docs/TEAM-WORKFLOW.md). Tóm tắt:

- **Nhánh theo vai** `<vai>/cpN-<chủ-đề>`, commit nhỏ, mỗi commit mang danh tính của thành viên (vd. `Amy Data (AI) <amy-data@vin-day28.invalid>`) và dòng `Co-Authored-By: Claude …`. `git log --format='%an' | sort | uniq -c` cho thấy đóng góp của từng thành viên.
- **PR + review chéo**: Platform ← Observability · Data ← Gateway · Gateway ← Agent · Agent ← Gateway (soát an toàn) · Observability ← Platform. Mọi PR mở bằng cùng tài khoản GitHub của Khoa nên review ghi dạng bình luận `[Review · Amy-<Tên>]`, không phải "Approve".
- **Merge vào `main`**: chỉ Khoa, sau khi đọc PR và review.
- **Mô hình**: subagent mặc định Claude Sonnet; việc khó (soát an toàn, lỗi khó) dùng Opus; việc vặt (tìm file, chạy một lệnh) dùng Haiku. Mô hình trả lời của **sản phẩm** (alias `llm`) là Claude Haiku qua OpenRouter, độc lập với mô hình của đội làm bài.

## Minh bạch

- Năm thành viên Amy là **AI**, không phải sinh viên khác. Mọi commit của họ có đuôi `(AI)` và email `@vin-day28.invalid` (không trỏ tới tài khoản GitHub nào).
- Khoa chịu trách nhiệm toàn bộ bài nộp: đọc, duyệt và merge từng PR, và giải thích được kiến trúc, phần tích hợp khi vấn đáp.
- Số liệu và bằng chứng trong `evidence/`, `submission/REPORT.md` là đầu ra thật của hệ thống; lỗi thật gặp phải ghi trong `submission/ERRORS-LOG.md`.
