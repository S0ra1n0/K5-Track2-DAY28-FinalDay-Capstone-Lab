# Quy trình làm việc của nhóm (đọc trước khi làm bất cứ việc gì)

Nhóm gồm **Nguyễn Lê Đăng Khoa** (người thật, Lead) và **5 subagent AI** (Claude Code) đóng vai thành viên. Phiên Claude chính làm **điều phối**: chia việc, gọi subagent, theo dõi tiến độ, nhắc luật. Giới thiệu đội: [submission/TEAM-AGENTS.md](../submission/TEAM-AGENTS.md).

Hạn nộp: **16/12/2026 23:59**. Ưu tiên: đủ 10 case chấp nhận + bằng chứng thật trước, phần cộng sau.

## 1. Vai và vùng sở hữu

Mỗi thành viên chỉ sửa file trong vùng của mình. Cần sửa vùng người khác: nói với điều phối, hoặc mở PR nhỏ và gắn chủ vùng vào review.

| Thành viên | Vai | Vùng sở hữu (đường dẫn) | Service |
|---|---|---|---|
| Khoa (Lead, người) | Tích hợp/Báo cáo, merge `main` | `submission/`, `TEAM.md`, demo | |
| Amy-Platform | Platform | `compose.yaml`, `compose/core.yaml`, `Makefile`, `scripts/`, `infra/minio/`, `.gitattributes`, `.gitignore`, `.env.example`, `README.md` | compose, mạng, volume, minio, `make up/stop/status`, `init-env`, chờ sẵn sàng |
| Amy-Data | Data | `compose/data.yaml`, `infra/postgres/`, `infra/kafka/`, `infra/connect/`, `data/`, `services/pipeline/`, `dags/`, `contracts/`, `docs/DATA-DECISIONS.md` | postgres, kafka, connect, register-cdc, airflow(+scheduler), pipeline, qdrant (+ collection `docs`) |
| Amy-Gateway | Gateway/Tools | `compose/agents.yaml` (phần của mình), `infra/litellm/`, `infra/vllm/`, `libs/authz/`, `services/mcp-data/`, `services/mcp-knowledge/`, `services/mcp-actions/`, `services/research-agent/` | vllm-embedding, litellm, 3 MCP, research-agent, `make models` |
| Amy-Agent | Agent | `compose/agents.yaml` (phần của mình), `services/agent-api/`, `services/sandbox-runner/`, `images/sandbox/` | agent-api, sandbox-runner |
| Amy-Observability | Observability + bộ test | `compose/observability.yaml`, `infra/prometheus/`, `infra/grafana/`, `infra/langfuse/`, `tests/acceptance/`, `make test`/`make verify` | prometheus, grafana, langfuse-web/worker, clickhouse, redis |

`evidence/`: ai làm chặng nào ghi `evidence/cpN-<chủ-đề>.txt` của chặng đó.

## 2. Hợp đồng chung (không ai được tự đổi; đổi thì báo điều phối)

- Compose project `vin-day28`; `compose.yaml` gốc chỉ `include:` 4 file trong `compose/`.
- Mạng: `core-net` (db, kafka, minio), `agents-net`, `obs-net`, `sandbox-net` (nội bộ, chỉ sandbox-runner), `models` (nội bộ, chỉ litellm ↔ vllm-embedding).
- Bản đồ mạng (service → mạng): postgres: core-net, agents-net · minio: core-net · kafka, connect, airflow: core-net · pipeline: core-net, agents-net · qdrant: core-net, agents-net · vllm-embedding: models · litellm: agents-net, models, obs-net · mcp-*, research-agent: agents-net · agent-api: agents-net, obs-net · sandbox-runner: agents-net, sandbox-net · prometheus: obs-net, agents-net, core-net · langfuse-web/worker: obs-net, core-net · clickhouse, redis, grafana: obs-net.
- Tên khóa dùng chung: Langfuse cho agent-api + LiteLLM là `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` (compose Langfuse gán chúng cho `LANGFUSE_INIT_PROJECT_PUBLIC_KEY` / `LANGFUSE_INIT_PROJECT_SECRET_KEY`); virtual key LiteLLM: `LITELLM_AGENT_KEY` (agent-api), `LITELLM_RESEARCH_KEY` (research-agent). `.env.example` sinh khóa dạng khác bằng chú thích `# gen:hex64` / `# gen:prefix=sk-` (xem README).
- Cổng host, **chỉ `127.0.0.1`**: agent-api 28101 · airflow 28102 · minio 28103/28104 · grafana 28105 · prometheus 28106 · qdrant 28107 · litellm 28108 · langfuse 28109 · research-agent 28111 · mcp-data 28112 · mcp-knowledge 28113 · mcp-actions 28114 · connect 28115 · pipeline 28116.
- Bí mật: chỉ trong `.env` (sinh bởi `scripts/init-env`) và `.llm.env` (key mô hình, người dùng tự đặt). Tên biến theo `.env.example`. `LLM_MODEL` đổi được model.
- **MinIO tự build từ source** (lab coach, 15/12: MinIO đã ngừng phát hành image trên Docker Hub/Quay): `infra/minio/Dockerfile` hai tầng, `golang:1.25-bookworm` chạy `go install github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z` và `github.com/minio/mc@RELEASE.2025-08-13T08-35-41Z` (`CGO_ENABLED=0`, `GOBIN=/out`), chép sang `debian:bookworm-slim`, `ENTRYPOINT ["minio"]`. Cùng image dùng cho job tạo bucket (gọi `mc`). Lần build đầu cần Internet, mất vài phút: `make up` phải build được từ máy trống.
- Python trong image: 3.12 (pipeline), 3.11+ cho các service khác; ghim phiên bản thư viện.
- Mọi service: `mem_limit`, healthcheck, `/health` (service tự build), `/metrics` (Prometheus).
- Định nghĩa dữ liệu: `confirmed_total_vnd` và `confirmed_order_count` tính trên đơn **`confirmed` + `paid`** (đơn đã thanh toán cũng đã qua xác nhận). Nhất quán giữa Gold, `serving.account_features`, câu trả lời agent.
- Sandbox: `runc` cứng hóa (Docker Desktop không có gVisor), ghi rõ trong báo cáo.
- Mô hình `llm`: OpenRouter → Claude Haiku (đổi qua `LLM_MODEL`).

## 3. Git

- **Danh tính commit** của từng subagent (bằng chứng đóng góp, minh bạch là AI):

  | Thành viên | `user.name` | `user.email` |
  |---|---|---|
  | Amy-Platform | `Amy Platform (AI)` | `amy-platform@vin-day28.invalid` |
  | Amy-Data | `Amy Data (AI)` | `amy-data@vin-day28.invalid` |
  | Amy-Gateway | `Amy Gateway (AI)` | `amy-gateway@vin-day28.invalid` |
  | Amy-Agent | `Amy Agent (AI)` | `amy-agent@vin-day28.invalid` |
  | Amy-Observability | `Amy Observability (AI)` | `amy-observability@vin-day28.invalid` |

  Dùng theo từng lệnh, **không** sửa git config: `git -c user.name="Amy Data (AI)" -c user.email="amy-data@vin-day28.invalid" commit -m "..."`. Việc tích hợp do Lead/điều phối dùng danh tính mặc định của repo.
- Nhánh: `<vai>/cpN-<chủ-đề>` (vd. `data/cp2-cdc`), tách từ `main` mới nhất. Cần việc chưa merge của người khác: tách từ nhánh đó và ghi "stacked on #N" trong PR; được merge nhánh phụ với nhau.
- Commit nhỏ, message tiếng Anh dạng `feat(pipeline): ...`, `fix(...)`, `chore(...)`, `docs(...)`; dòng cuối message: `Co-Authored-By: Claude <tên model đang chạy, vd. Sonnet 5.5> <noreply@anthropic.com>`.
- `git push -u origin <nhánh>` rồi `gh pr create --base main` theo mẫu `.github/pull_request_template.md`; thân PR kết thúc bằng `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- **Không bao giờ**: merge vào `main`, push thẳng `main`, force-push nhánh đã có review, squash/rewrite lịch sử, `--no-verify`. **Chỉ Khoa merge PR vào `main`.**
- **Review chéo**: mọi PR có ít nhất một review của thành viên khác (cùng tài khoản GitHub nên dùng `gh pr review <số> --comment --body "[Review · Amy-<Tên>] ..."`; không tự approve PR của mình). Cặp review mặc định:

  | PR của | Người review |
  |---|---|
  | Platform | Observability |
  | Data | Gateway |
  | Gateway | Agent |
  | Agent | Gateway (soát an toàn: JWT, sandbox, HITL) |
  | Observability | Platform |

## 4. Luật (nhắc lại trong mỗi PR)

1. **Không commit bí mật**: `.env`, `.llm.env`, khóa, token, mật khẩu. Không in bí mật ra log, trace, evidence. Lộ khóa = −15 điểm.
2. **Không hardcode** ID, giá trị, kết quả test (`C-1001`, số tiền...) trong code hay test. Test so với sự thật đọc độc lập. Hardcode = −20.
3. Đúng hợp đồng `docs/API-SPEC.md`: đường dẫn, body, mã lỗi, tên tool ngắn, tên metric.
4. `make up` từ máy trống dựng được, chạy lại không hỏng; cổng `127.0.0.1`; mọi service có `mem_limit`.
5. Hai lớp phân quyền: backend **và** từng MCP server tự verify JWT.
6. Bằng chứng trong `evidence/` là **đầu ra thật**; không sửa tay số liệu.
7. File văn bản dùng **LF** (máy dev có `core.autocrlf=true`; `.gitattributes` ép LF). Ghi evidence tiếng Việt bằng Git Bash (`… 2>&1 | tee evidence/x.txt`), không dùng `>` của PowerShell 5.1 (UTF-16).
8. Lỗi thật gặp phải: ghi một dòng vào **file của vai mình** `submission/errors/<vai>.md` (platform, data, gateway, agent, observability, lead), không ghi vào file chung (tránh xung đột PR); báo cáo cần ≥ 5 lỗi thật.
9. Mọi service chạy dài hạn đặt `restart: unless-stopped`; job chạy một lần đặt `restart: "no"` (`scripts/wait-ready` dựa vào đó để phân biệt).
10. Đường dẫn tương đối trong file `compose/*.yaml` tính theo thư mục `compose/` (dùng `../infra/...`, `../.llm.env`, `../models`).

## 5. Báo cáo của subagent khi xong một việc

Trả về cho điều phối: nhánh + link PR; việc đã làm; lệnh tự kiểm đã chạy và kết quả thật (dán phần quan trọng); việc còn dở hoặc phụ thuộc người khác; lỗi thật đã gặp. Không nói "đã xong" khi chưa chạy kiểm.
