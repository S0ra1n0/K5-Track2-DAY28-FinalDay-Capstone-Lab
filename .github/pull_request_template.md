## Thay đổi
<!-- CP nào, service nào, làm gì -->

## Tự kiểm (dán đầu ra thật)
<!-- lệnh đã chạy + kết quả; file evidence/ liên quan -->

## Nhắc luật (đánh dấu khi đã soát)
- [ ] Không có bí mật trong diff, log, evidence (`.env`, `.llm.env`, khóa, token, mật khẩu)
- [ ] Không hardcode ID/giá trị/kết quả test
- [ ] Đúng hợp đồng `docs/API-SPEC.md` (đường dẫn, mã lỗi, tên tool ngắn, tên metric)
- [ ] Cổng chỉ `127.0.0.1`, service có `mem_limit` và healthcheck
- [ ] Chỉ sửa file trong vùng sở hữu (hoặc đã báo chủ vùng)
- [ ] File văn bản LF, evidence UTF-8
- [ ] Lỗi thật đã gặp được ghi vào `submission/errors/<vai>.md`
- [ ] Service dài hạn có `restart: unless-stopped`; đường dẫn trong `compose/*.yaml` theo `../`

## Review
Người review: <!-- Amy-... theo docs/TEAM-WORKFLOW.md -->

🤖 Generated with [Claude Code](https://claude.com/claude-code)
