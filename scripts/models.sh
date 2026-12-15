#!/bin/sh
# Tải mô hình embedding 384 chiều vào ./models/<tên> bằng một container tạm (không cần Python trên máy chủ).
# Idempotent: đã có model.safetensors thì bỏ qua. POSIX sh (Linux/macOS/Git Bash).
set -eu

REPO="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION="e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
NAME="paraphrase-multilingual-MiniLM-L12-v2"

ROOT=$(cd "$(dirname "$0")/.." && pwd)
DEST="$ROOT/models/$NAME"

if [ -f "$DEST/model.safetensors" ] && [ -f "$DEST/config.json" ] && [ -f "$DEST/tokenizer.json" ]; then
  echo "models: $NAME đã có tại models/$NAME, bỏ qua"
  exit 0
fi

mkdir -p "$ROOT/models"
echo "models: tải $REPO@$REVISION vào models/$NAME (chỉ file vLLM cần)"
# MSYS_NO_PATHCONV: Git Bash không được đổi /models thành đường dẫn Windows
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "$ROOT/models:/models" \
  -e HF_HUB_DOWNLOAD_TIMEOUT=30 -e HF_HUB_DISABLE_XET=1 -e HF_REPO="$REPO" -e HF_REV="$REVISION" -e HF_NAME="$NAME" \
  python:3.12-slim sh -c '
    pip install --no-cache-dir -q "huggingface_hub>=0.24,<2" &&
    python - <<PY
import os
from huggingface_hub import snapshot_download
snapshot_download(
    repo_id=os.environ["HF_REPO"],
    revision=os.environ["HF_REV"],
    local_dir="/models/" + os.environ["HF_NAME"],
    allow_patterns=["*.json", "1_Pooling/*", "model.safetensors", "sentencepiece.bpe.model"],
    ignore_patterns=["onnx/*", "openvino/*"],
)
PY
    rm -rf "/models/$HF_NAME/.cache" &&
    chmod -R a+rX /models
  '
echo "models: xong ($(du -sh "$DEST" | cut -f1))"
