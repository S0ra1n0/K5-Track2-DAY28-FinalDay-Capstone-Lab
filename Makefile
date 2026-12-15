# Makefile của nhóm. Recipe chỉ dùng POSIX sh (Linux/macOS của giảng viên; Git Bash trên Windows dev).
# Mục tiêu bắt buộc: models up test verify stop status. Mục tiêu của người khác chỉ gọi script của họ.
SHELL := /bin/sh
.DEFAULT_GOAL := help
.PHONY: help init-env pull models up test verify stop status clean

help:
	@echo "Mục tiêu: init-env pull models up test verify stop status clean"

# Sinh .env (idempotent, không ghi đè giá trị đã có)
init-env:
	@sh scripts/init-env

# Kéo trước image ghim (tùy chọn, tiết kiệm thời gian)
pull:
	@sh scripts/prefetch-images

# Tải mô hình embedding vào ./models (Gateway: scripts/models.sh, CP4)
models:
	@if [ -f scripts/models.sh ]; then sh scripts/models.sh; \
	else echo "make models: chưa có scripts/models.sh (Gateway, CP4)" >&2; exit 1; fi

# Dựng toàn bộ, chờ sẵn sàng. Chạy lại an toàn (idempotent).
up: init-env
	@if [ ! -f .llm.env ]; then \
	  echo "make up: thiếu .llm.env (khóa mô hình của nhóm, không nằm trong repo)." >&2; \
	  echo "  Tạo file .llm.env gồm các dòng:  OPENROUTER_API_KEY=<khóa>  và  LLM_MODEL=openrouter/anthropic/claude-haiku-4.5" >&2; \
	  echo "  (xem .env.example; chmod 600 .llm.env)" >&2; \
	  exit 1; \
	fi
	@if [ -f scripts/models.sh ] && [ -z "$$(ls -A models 2>/dev/null)" ]; then \
	  echo "make up: ./models trống, chạy scripts/models.sh trước"; sh scripts/models.sh || exit 1; \
	fi
	docker compose up -d --build
	@sh scripts/wait-ready

# Bộ chấp nhận (Observability: tests/acceptance/run.py, CP6)
test:
	@if [ -f tests/acceptance/run.py ]; then \
	  if command -v python3 >/dev/null 2>&1; then py=python3; elif command -v python >/dev/null 2>&1; then py=python; else py="py -3"; fi; \
	  $$py tests/acceptance/run.py; \
	else echo "make test: chưa có tests/acceptance/run.py (Observability, CP6)" >&2; exit 1; fi

# Kiểm từng chặng (Observability: scripts/verify.sh, CP6)
verify:
	@if [ -f scripts/verify.sh ]; then sh scripts/verify.sh; \
	else echo "make verify: chưa có scripts/verify.sh (Observability, CP6)" >&2; exit 1; fi

# Dừng, GIỮ volume (dữ liệu còn nguyên)
stop:
	docker compose down

# Bảng container + health
status:
	@docker compose ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Health}}\t{{.Ports}}'

# Dừng và xóa cả volume (mất dữ liệu: dùng để test máy trống)
clean:
	@echo "CẢNH BÁO: sắp xóa toàn bộ volume của project vin-day28 (mất dữ liệu Postgres, MinIO, ...)."
	@echo "Nhấn Ctrl+C trong 5 giây để hủy..."; sleep 5
	docker compose down -v --remove-orphans
