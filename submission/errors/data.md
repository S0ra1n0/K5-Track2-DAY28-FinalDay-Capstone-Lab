# Lỗi thật · Amy-Data

| Ngày giờ | Thành viên | Triệu chứng | Nguyên nhân gốc | Cách sửa | PR/commit |
|---|---|---|---|---|---|
| 2026-12-15 16:50 | Amy-Data | Lần chạy tự kiểm CP1 đầu tiên "thành công" nhưng mọi phép thử quyền của `agent_app`/`cdc`/`ingest` không in gì (chỉ in dòng tiêu đề), nên chưa chứng minh được gì | Hàm trợ giúp truyền câu SQL qua đối số vị trí sai khi gọi `docker compose exec ... sh -c`, `psql -c` nhận chuỗi rỗng và thoát im lặng, mã thoát vẫn 0 | Truyền role/mật khẩu/DB/SQL qua biến môi trường `-e` của `docker compose exec`, in rõ đầu ra mong đợi cho từng phép thử rồi chạy lại cả từ volume rỗng; kiểm bằng mắt thấy đủ `permission denied`/`INSERT 0 1` | CP1 `data/cp1-postgres-qdrant` |
