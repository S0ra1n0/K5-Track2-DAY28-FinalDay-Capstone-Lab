# Capstone Day 28 · Trợ lý dữ liệu nội bộ (nhóm Khoa + 5 subagent Amy)

Nền tảng "trợ lý dữ liệu nội bộ" chạy bằng Docker Compose (project `vin-day28`): Postgres (CRM/ERP) → Debezium → Kafka → lakehouse Delta trên MinIO (Bronze/Silver/Gold, Airflow) → agent (FastAPI + LangChain, phân quyền JWT, duyệt người, sandbox) qua LiteLLM và 3 MCP server; quan sát bằng Prometheus, Grafana, Langfuse. Đề bài gốc: [docs/DE-BAI.md](docs/DE-BAI.md).

## Yêu cầu máy

- Docker Desktop (hoặc Docker Engine) có `docker compose` v2, cấp **>= 12 GiB RAM, 6 CPU** (laptop 16 GiB là mức tối thiểu).
- `git`, `make`, `curl`, `jq`, `openssl` (có sẵn trong Git Bash), Python 3.11+.
- Internet lần đầu (kéo image, build MinIO từ source mất vài phút, tải mô hình embedding).
- Khóa mô hình ngôn ngữ của người chạy (OpenRouter, OpenAI, Anthropic...). Repo không chứa khóa.

## Chạy từ máy trống (8 lệnh)

```sh
git clone <url-repo> vin-day28 && cd vin-day28
cat > .llm.env <<'EOF'
OPENROUTER_API_KEY=<khóa của bạn>
LLM_MODEL=openrouter/anthropic/claude-haiku-4.5
EOF
chmod 600 .llm.env          # bỏ qua lỗi trên Windows
make models                 # tải mô hình embedding vào ./models (một lần)
make up                     # sinh .env, dựng toàn bộ, tự chờ sẵn sàng (chạy lại an toàn)
make status                 # bảng container + health
make test                   # bộ chấp nhận 10 case
make stop                   # dừng, giữ dữ liệu
```

Tùy chọn: `make pull` kéo trước image; `make verify` kiểm từng chặng; `make clean` dừng và **xóa volume** (có đếm ngược 5 giây).
`.env` (bí mật nội bộ) do `scripts/init-env` sinh ngẫu nhiên, không ghi đè giá trị đã có. Đổi mô hình bằng `LLM_MODEL` trong `.llm.env`.

Cú pháp sinh khóa trong `.env.example` (biến trống = bí mật tự sinh; chú thích chỉ có tác dụng khi giá trị trống):

| Dòng trong `.env.example` | Kết quả trong `.env` |
|---|---|
| `NAME=` | 32 ký tự hex ngẫu nhiên |
| `NAME=  # gen:hex64` | 64 ký tự hex (`hexN`: N ký tự) |
| `NAME=  # gen:prefix=pk-lf-` | `pk-lf-` + 32 hex |
| `NAME=  # gen:prefix=sk-,hex48` | `sk-` + 48 hex (nhiều mục cách nhau bằng dấu phẩy) |
| `NAME=giá-trị` | không bí mật, giữ nguyên |

`ENV_FILE=/đường/dẫn/.env sh scripts/init-env` ghi vào file `.env` khác (mặc định `./.env`).

## Cổng (chỉ `127.0.0.1`)

| Cổng | Service | Cổng | Service |
|---|---|---|---|
| 28101 | agent-api | 28109 | langfuse-web |
| 28102 | airflow | 28111 | research-agent |
| 28103 / 28104 | minio (S3 / console) | 28112 | mcp-data |
| 28105 | grafana | 28113 | mcp-knowledge |
| 28106 | prometheus | 28114 | mcp-actions |
| 28107 | qdrant | 28115 | connect (Debezium) |
| 28108 | litellm | 28116 | pipeline |

Mạng: `core-net`, `agents-net`, `obs-net`, `sandbox-net` (nội bộ), `models` (nội bộ). Chi tiết: [docs/SERVICES.md](docs/SERVICES.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Vai trò

Nhóm gồm một người thật và 5 subagent AI (Claude Code), mỗi vai một vùng mã và một danh tính commit riêng. Xem [TEAM.md](TEAM.md), [submission/TEAM-AGENTS.md](submission/TEAM-AGENTS.md), quy trình [docs/TEAM-WORKFLOW.md](docs/TEAM-WORKFLOW.md).

| Vai | Thành viên | Phạm vi |
|---|---|---|
| Lead, tích hợp, báo cáo | Khoa (người) | merge `main`, demo, báo cáo |
| Platform | Amy-Platform | compose, mạng, MinIO, Makefile, init-env |
| Data | Amy-Data | Postgres, Kafka, CDC, pipeline, Airflow, Qdrant |
| Gateway/Tools | Amy-Gateway | LiteLLM, vLLM embedding, JWT/RBAC, MCP, A2A |
| Agent | Amy-Agent | agent-api, HITL, sandbox-runner |
| Observability | Amy-Observability | Prometheus, Grafana, Langfuse, bộ test |

## Ghi chú Windows

Chạy mọi lệnh trong **Git Bash** (Makefile dùng `sh`). Cần cài `make` (ví dụ `choco install make` hoặc `winget install GnuWin32.Make`). Git có `core.autocrlf=true`; repo ép LF bằng `.gitattributes`. `chmod 600` không có tác dụng trên NTFS; `.env` và `.llm.env` được bảo vệ bằng `.gitignore`. Một số image chỉ có amd64 (vllm-embedding): chạy qua `platform: linux/amd64`.

## Trạng thái

| Chặng | Nội dung | Trạng thái |
|---|---|---|
| CP0 | Khung repo, compose rỗng hợp lệ, Makefile, init-env, README | xong (PR chờ merge) |
| CP1 | Core: MinIO tự build + bucket, `make up` thật | chưa |
| CP2 | Dữ liệu và CDC | chưa |
| CP3 | Lakehouse + Airflow | chưa |
| CP4 | Gateway, MCP, A2A | chưa |
| CP5 | Agent | chưa |
| CP6 | Quan sát + bộ test | chưa |
| CP7 | Tích hợp, máy trống 3 lần | chưa |

Bằng chứng từng chặng: thư mục [evidence/](evidence/).
