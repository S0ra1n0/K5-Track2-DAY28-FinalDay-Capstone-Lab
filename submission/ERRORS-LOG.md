# Nhật ký lỗi thật (nguồn cho mục 9 của REPORT.md, cần ≥ 5)

| Ngày giờ | Thành viên | Triệu chứng | Nguyên nhân gốc | Cách sửa | PR/commit |
|---|---|---|---|---|---|
| 2026-12-15 16:24 | Amy-Platform | `make` báo không tìm thấy trên máy dev Windows (`which make`), nên không chạy được `make up/status` ở CP0 | Windows/Git Bash không kèm GNU make; Makefile chỉ có thể kiểm bằng đọc và chạy từng script bằng `sh` | Giữ recipe POSIX, kiểm cú pháp bằng `sh -n` và chạy riêng từng script; cài make (choco/winget) trước CP1; ghi vào README mục Windows | CP0 `platform/cp0-skeleton` |
| 2026-12-15 16:24 | Amy-Platform | Sau `git mv README.md docs/DE-BAI.md`, link tương đối trong DE-BAI.md vỡ (ảnh kiến trúc, guides/, RUBRIC.md...) | File chuyển xuống thư mục con nên đường dẫn cần `../`; lần sed đầu còn để sót link cùng thư mục (`docs/...`) | Viết lại link: ngoài docs/ thêm `../`, trong docs/ bỏ tiền tố; soát lại bằng grep | CP0 `platform/cp0-skeleton` |
