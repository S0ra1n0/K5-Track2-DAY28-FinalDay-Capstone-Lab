# Lỗi thật · Lead/Tích hợp

| Ngày giờ | Thành viên | Triệu chứng | Nguyên nhân gốc | Cách sửa | PR/commit |
|---|---|---|---|---|---|
| 2026-12-15 17:30 | Lead (điều phối) | `make up` tích hợp CP1 dừng ở `litellm-keys` exit 1: HTTP 400 "Key with alias 'agent-api' already exists" | Khi tự kiểm trong worktree riêng, Gateway đăng ký virtual key bằng `.env` của worktree (giá trị khác `.env` dùng chung) vào Postgres dùng chung; job kiểm theo giá trị key nên coi key của `.env` chung là chưa có rồi vấp alias trùng | Xóa 2 key lệch bằng `/key/delete` (`key_aliases`) rồi chạy lại `make up`; quy tắc mới: worktree chỉ copy `.env` từ MAIN, không sinh `.env` riêng khi dùng DB chung. Máy trống không gặp (DB rỗng) | `lead/cp1-integration` |
| 2026-12-15 17:31 | Lead (điều phối) | Lệnh `make up 2>&1 \| tail` in `exit=0` dù `make` báo `Error 1` | `$?` sau pipe là mã của `tail`, không phải của `make` | Dùng `${PIPESTATUS[0]}` khi cần mã thoát qua pipe | `lead/cp1-integration` |
| 2026-12-15 17:38 | Lead (điều phối) | Script tự kiểm CP1: `curl --data-binary @/tmp/x.json` báo "error encountered when reading a file" | Đặt `MSYS_NO_PATHCONV=1` cho cả script nên Git Bash không đổi `/tmp/...` sang đường dẫn Windows cho `curl.exe` | Ghi file tạm vào thư mục dạng `C:/...` truyền qua đối số; chỉ đặt `MSYS_NO_PATHCONV` cho lệnh `docker` cần | `lead/cp1-integration` |
