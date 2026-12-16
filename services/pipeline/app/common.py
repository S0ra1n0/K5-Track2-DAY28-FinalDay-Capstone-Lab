"""Cấu hình, truy cập MinIO/Delta, lineage và metrics dùng chung cho các bước pipeline."""
import json
import os
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone

import boto3
import pyarrow as pa
from botocore.config import Config
from deltalake import DeltaTable, write_deltalake
from prometheus_client import Counter, Gauge

BUCKET = os.environ.get("LAKE_BUCKET", "lake")
S3_ENDPOINT = os.environ.get("S3_ENDPOINT", "http://minio:9000")
S3_USER = os.environ.get("MINIO_ROOT_USER", "")
S3_PASSWORD = os.environ.get("MINIO_ROOT_PASSWORD", "")
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092")
CDC_TOPICS = [t for t in os.environ.get(
    "CDC_TOPICS", "vin.crm.accounts,vin.erp.orders,vin.erp.credit_requests").split(",") if t]
DOCS_DIR = os.environ.get("DOCS_DIR", "/data/docs")
CONTRACTS_DIR = os.environ.get("CONTRACTS_DIR", "/contracts")
LITELLM_URL = os.environ.get("LITELLM_URL", "http://litellm:4000")
LITELLM_KEY = os.environ.get("LITELLM_PIPELINE_KEY", "")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://qdrant:6333")
QDRANT_KEY = os.environ.get("QDRANT_API_KEY", "")
PG_DSN = os.environ.get("PG_DSN", "")  # postgresql://ingest:...@postgres:5432/capstone
EMBED_DIM = 384
NS = "vin-day28"

STORAGE = {
    "AWS_ENDPOINT_URL": S3_ENDPOINT,
    "AWS_ACCESS_KEY_ID": S3_USER,
    "AWS_SECRET_ACCESS_KEY": S3_PASSWORD,
    "AWS_REGION": "us-east-1",
    "AWS_ALLOW_HTTP": "true",
    "AWS_S3_ALLOW_UNSAFE_RENAME": "true",  # một writer duy nhất (khóa trong tiến trình), không cần DynamoDB lock
}

# Một khóa cho chuỗi CDC, một cho chuỗi tài liệu: các bước của cùng chuỗi không chạy chồng nhau.
LOCKS = {"cdc": threading.Lock(), "docs": threading.Lock()}


class ContractViolation(Exception):
    def __init__(self, message, failed):
        super().__init__(message)
        self.message, self.failed = message, failed


class StepError(Exception):
    """Lỗi hạ tầng (Kafka/LiteLLM/Qdrant...): HTTP 502, Airflow được phép retry."""


# ---------------------------------------------------------------- metrics
STEPS = Counter("day28_pipeline_steps_total", "Số lần chạy bước pipeline", ["step", "outcome"])
G_VERSION = Gauge("day28_pipeline_gold_version", "Phiên bản Gold đã công bố")
G_PUBLISHED = Gauge("day28_pipeline_published_seconds", "Unix time (s) lần công bố Gold gần nhất")
G_CDC_DELAY = Gauge("day28_pipeline_cdc_delay_seconds", "Độ trễ CDC: nguồn -> bronze của sự kiện mới nhất (0 khi đã bắt kịp)")
G_HEARTBEAT = Gauge("day28_pipeline_bronze_heartbeat_seconds", "Unix time (s) lần chạy bước bronze gần nhất (nhịp tim độ tươi)")
G_BRONZE_AGE = Gauge("day28_pipeline_bronze_age_seconds", "Số giây từ nhịp tim bronze gần nhất (tính lúc scrape)")
G_QUARANTINE = Gauge("day28_pipeline_quarantine_rows", "Số dòng/vi phạm trong lần quarantine gần nhất", ["kind"])
CONTRACT_FAIL = Counter("day28_pipeline_contract_failures_total", "Số check contract vi phạm", ["contract"])
_hb = {"t": 0.0}
G_BRONZE_AGE.set_function(lambda: (time.time() - _hb["t"]) if _hb["t"] else float("nan"))


def heartbeat():
    _hb["t"] = time.time()
    G_HEARTBEAT.set(_hb["t"])
    try:
        put_json("manifests/heartbeat.json", {"bronze_heartbeat": _hb["t"]})
    except Exception:
        pass


# ---------------------------------------------------------------- S3
_s3 = None


def s3():
    global _s3
    if _s3 is None:
        _s3 = boto3.client(
            "s3", endpoint_url=S3_ENDPOINT, aws_access_key_id=S3_USER, aws_secret_access_key=S3_PASSWORD,
            region_name="us-east-1", config=Config(signature_version="s3v4", s3={"addressing_style": "path"}))
    return _s3


def ensure_bucket():
    try:
        s3().head_bucket(Bucket=BUCKET)
    except Exception:
        s3().create_bucket(Bucket=BUCKET)


def put_json(key, obj):
    s3().put_object(Bucket=BUCKET, Key=key, Body=json.dumps(obj, ensure_ascii=False, default=str).encode(),
                    ContentType="application/json")


def get_json(key, default=None):
    try:
        return json.loads(s3().get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except s3().exceptions.NoSuchKey:
        return default


def list_keys(prefix):
    out, token = [], None
    while True:
        kw = {"Bucket": BUCKET, "Prefix": prefix}
        if token:
            kw["ContinuationToken"] = token
        r = s3().list_objects_v2(**kw)
        out += [o["Key"] for o in r.get("Contents", [])]
        if not r.get("IsTruncated"):
            return out
        token = r["NextContinuationToken"]


# ---------------------------------------------------------------- Delta
def uri(name):
    return f"s3://{BUCKET}/{name}"


def open_table(name, version=None):
    try:
        return DeltaTable(uri(name), storage_options=STORAGE, version=version)
    except Exception as e:  # bảng chưa tồn tại
        if "not a Delta table" in str(e) or "NoSuchKey" in str(e) or "No such file" in str(e) or "TableNotFound" in type(e).__name__:
            return None
        raise


def read_table(name, version=None):
    dt = open_table(name, version)
    return dt.to_pyarrow_table() if dt else None


def table_version(name):
    dt = open_table(name)
    return dt.version() if dt else None


def write_table(name, table: pa.Table, mode="overwrite"):
    write_deltalake(uri(name), table, mode=mode, storage_options=STORAGE,
                    schema_mode="overwrite" if mode == "overwrite" else None)
    return table_version(name)


def same_content(a: pa.Table, b: pa.Table):
    if a is None or b is None or a.schema.names != b.schema.names or a.num_rows != b.num_rows:
        return False
    keys = [(n, "ascending") for n in a.schema.names]
    try:
        return a.sort_by(keys).equals(b.select(a.schema.names).sort_by(keys).cast(a.schema))
    except Exception:
        return False


TABLES = ["bronze/cdc", "bronze/documents", "quarantine/cdc", "silver/accounts", "silver/orders",
          "silver/credit_requests", "silver/documents", "gold/account_facts", "gold/region_summary"]


# ---------------------------------------------------------------- lineage (OpenLineage)
_recent = deque(maxlen=500)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def emit_lineage(event_type, step, run_id, airflow_run_id, inputs=(), outputs=(), row_count=None, error=None):
    ev = {
        "eventType": event_type,
        "eventTime": now_iso(),
        "producer": "https://github.com/vin-day28/pipeline",
        "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
        "run": {"runId": run_id, "facets": {"airflow": {"runId": airflow_run_id}}},
        "job": {"namespace": NS, "name": f"pipeline.{step}"},
        "inputs": [{"namespace": NS, "name": n} for n in inputs],
        "outputs": [{"namespace": NS, "name": n, "outputFacets": (
            {"outputStatistics": {"rowCount": row_count}} if row_count is not None else {})} for n in outputs],
        "rowCount": row_count,
    }
    if error:
        ev["run"]["facets"]["errorMessage"] = {"message": str(error)[:500], "programmingLanguage": "python"}
    _recent.append(ev)
    now = datetime.now(timezone.utc)
    try:
        put_json(f"lineage/{now:%Y%m%d}/{int(now.timestamp() * 1000):013d}-{step}-{event_type}-{run_id[:8]}.json", ev)
    except Exception:
        pass
    return ev


def recent_lineage(limit):
    keys = []
    now = datetime.now(timezone.utc)
    for back in range(3):  # hôm nay, hôm qua, hôm kia
        day = datetime.fromtimestamp(now.timestamp() - 86400 * back, timezone.utc)
        keys = sorted(list_keys(f"lineage/{day:%Y%m%d}/")) + keys
        if len(keys) >= limit:
            break
    return [get_json(k) for k in reversed(keys[-limit:])]


def get_progress():
    return get_json("manifests/progress.json", {}) or {}


def set_progress(**kw):
    p = get_progress()
    p.update(kw)
    put_json("manifests/progress.json", p)


def bronze_pending():
    """Còn việc dở: bản bronze hiện tại chưa được công bố và cũng không bị chặn bởi contract (422)."""
    v = table_version("bronze/cdc")
    p = get_progress()
    return v is not None and v not in (p.get("published_bronze_version"), p.get("blocked_bronze_version"))


def new_run():
    return str(uuid.uuid4())
