# MinIO tự build từ source (MinIO đã ngừng phát hành image). Dùng cho service `minio` và job `minio-init` (mc).
FROM golang:1.25-bookworm AS build
ENV CGO_ENABLED=0 GOBIN=/out GOPROXY=https://proxy.golang.org/
RUN go install github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z \
 && go install github.com/minio/mc@RELEASE.2025-08-13T08-35-41Z

FROM debian:bookworm-slim
# ca-certificates: mc/minio gọi được endpoint HTTPS (vd. KMS, webhook) nếu sau này cần.
# User không phải root (uid 10001); /data thuộc user này nên named volume mới tạo ghi được.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
 && apt-get clean \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin minio \
 && mkdir /data && chown minio:minio /data
COPY --from=build /out/minio /out/mc /usr/local/bin/
USER minio
ENTRYPOINT ["minio"]
