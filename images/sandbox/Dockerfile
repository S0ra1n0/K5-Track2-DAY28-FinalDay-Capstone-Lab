# Image cố định cho mã người dùng chạy thử (sandbox-runner). Không cài thêm gì: chỉ thư viện chuẩn Python.
# Build: docker compose build sandbox-image  (gắn thẻ vin-day28/sandbox:1)
FROM python:3.12-slim
# Người gọi không chọn được image: runner luôn dùng đúng thẻ này.
USER 65534:65534
WORKDIR /tmp
CMD ["python", "-I", "-c", "print('sandbox ok')"]
