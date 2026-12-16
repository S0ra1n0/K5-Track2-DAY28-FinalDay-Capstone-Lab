# Lỗi thật · Amy-Data

| Ngày giờ | Thành viên | Triệu chứng | Nguyên nhân gốc | Cách sửa | PR/commit |
|---|---|---|---|---|---|
| 2026-12-15 16:50 | Amy-Data | Lần chạy tự kiểm CP1 đầu tiên "thành công" nhưng mọi phép thử quyền của `agent_app`/`cdc`/`ingest` không in gì (chỉ in dòng tiêu đề), nên chưa chứng minh được gì | Hàm trợ giúp truyền câu SQL qua đối số vị trí sai khi gọi `docker compose exec ... sh -c`, `psql -c` nhận chuỗi rỗng và thoát im lặng, mã thoát vẫn 0 | Truyền role/mật khẩu/DB/SQL qua biến môi trường `-e` của `docker compose exec`, in rõ đầu ra mong đợi cho từng phép thử rồi chạy lại cả từ volume rỗng; kiểm bằng mắt thấy đủ `permission denied`/`INSERT 0 1` | CP1 `data/cp1-postgres-qdrant` |
| 2026-12-16 19:40 | Amy-Data | Worktree tạo ra ở `main`, không có `docs/CONTRACTS.md` dù đề nói tách từ `lead/cp2-contracts` | Worktree agent mặc định tách từ `main`; nhánh hợp đồng (PR #7) chưa merge | `git checkout -b data/cp2-cdc origin/lead/cp2-contracts` trước khi viết code, ghi "stacked on #7" trong PR | CP2 `data/cp2-cdc` |
| 2026-12-16 20:10 | Amy-Data | Tự kiểm CP2 lần đầu in `end_offset=` rỗng, `Do tre ... giay` rỗng nhưng script vẫn chạy tiếp và vẫn sửa/xóa dữ liệu thật | `kafka.tools.GetOffsetShell` không còn trong Kafka 3.9 (dùng `kafka-get-offsets.sh`), Git Bash không có `bc`; lỗi bị `2>/dev/null` nuốt nên không dừng | Đổi sang `kafka-get-offsets.sh --time -1`, tính mili giây bằng số học bash, đếm message theo `op` từ đầu topic thay vì so offset; chạy lại. Hệ quả: topic giữ thêm các sự kiện sửa/xóa của lần chạy hỏng (đã ghi trong evidence) | CP2 `data/cp2-cdc` |
| 2026-12-16 20:15 | Amy-Data | `docker pull quay.io/debezium/connect` báo `TLS handshake timeout` | Mạng chập chờn tới quay.io | Thử lại vòng lặp 3 lần, lần sau image đã có sẵn | CP2 `data/cp2-cdc` |
| 2026-12-16 20:20 | Amy-Data | Đếm dòng `erp.credit_requests` là 321 trong khi bộ sinh in 320 | Một thành viên khác đã tạo thử 1 yêu cầu (`R-...`, key không phải `seed-N`) trên DB dùng chung trong lúc test CP4 | Đếm snapshot theo `op=r` trong topic (đúng 320) và ghi nhận dòng `op=c` thêm; không xóa dữ liệu của người khác | CP2 `data/cp2-cdc` |

- CP3 (pipeline): `pip install` trong image `pipeline` mất ~40 phút vì mạng chậm (~80 kB/s); không phải lỗi mã. Ghi lại để lần build sau chờ hoặc dùng cache.
- CP3 (selfcheck): `airflow dags list-runs -o json` in cảnh báo lên stdout làm hỏng JSON; chuyển sang REST API của Airflow (`/api/v1/dags/.../dagRuns`).
- CP3 (Git Bash): `docker exec ... /opt/kafka/...` bị đổi đường dẫn thành `C:/Program Files/Git/...`; đặt `MSYS_NO_PATHCONV=1`.
