# TEAM

| Họ tên | MSSV | GitHub | Vai chính | Vai phụ |
|---|---|---|---|---|
| Nguyễn Lê Đăng Khoa | 2A202603847 | S0ra1n0 | Lead · Tích hợp/Báo cáo (merge `main`, demo, báo cáo) | Duyệt an toàn cuối (case 4, 7, 10) |
| Amy-Platform (subagent AI) | | commit `Amy Platform (AI)` | Platform | Review PR Observability |
| Amy-Data (subagent AI) | | commit `Amy Data (AI)` | Data | |
| Amy-Gateway (subagent AI) | | commit `Amy Gateway (AI)` | Gateway/Tools | Soát an toàn, review PR Data và Agent |
| Amy-Agent (subagent AI) | | commit `Amy Agent (AI)` | Agent | Review PR Gateway |
| Amy-Observability (subagent AI) | | commit `Amy Observability (AI)` | Observability | Bộ test chấp nhận, review PR Platform |

Năm thành viên Amy là subagent AI (Claude Code), xem [submission/TEAM-AGENTS.md](submission/TEAM-AGENTS.md) và [docs/TEAM-WORKFLOW.md](docs/TEAM-WORKFLOW.md).

Vai gợi ý (nhóm 3 người gộp bớt, nhóm 6 người tách riêng):
- **Platform**: compose, mạng, volume, healthcheck, `make up`, secret/env.
- **Data**: Postgres, dữ liệu mẫu, Debezium, Kafka, Airflow, Delta, contract, lineage, Qdrant.
- **Gateway/Tools**: LiteLLM, JWT/RBAC, 3 MCP server, A2A research agent.
- **Agent**: Agent API, bộ nhớ, duyệt người, idempotency, prompt, sandbox-runner.
- **Observability**: Prometheus, SLO, Grafana, Langfuse, bộ test chấp nhận.
- **Tích hợp/Báo cáo** (nhóm lớn): `make up`/`make test`, báo cáo, demo.
