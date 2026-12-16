"""Bronze (Kafka -> Delta) và Silver (mới nhất theo khóa)."""
import json
import re
import time

import duckdb
import pyarrow as pa

from . import common as c

PART = 10 ** 12  # offset_id = partition * 10^12 + offset
ID_RE = re.compile(r"^[A-Za-z]+-[0-9]+$")
BRONZE_SCHEMA = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("key_id", pa.string()),
                           ("op", pa.string()), ("after_json", pa.string()), ("source_ms", pa.int64())])
QUAR_SCHEMA = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("reason", pa.string()),
                         ("raw_key", pa.string()), ("raw_value", pa.string()), ("quarantined_ms", pa.int64())])

SILVER = {
    "accounts": ("vin.crm.accounts", pa.schema([("id", pa.string()), ("display_name", pa.string()), ("region", pa.string()),
                 ("segment", pa.string()), ("status", pa.string()), ("credit_vnd", pa.int64()), ("updated_at", pa.string())])),
    "orders": ("vin.erp.orders", pa.schema([("id", pa.string()), ("account_id", pa.string()), ("amount_vnd", pa.int64()),
               ("status", pa.string()), ("updated_at", pa.string())])),
    "credit_requests": ("vin.erp.credit_requests", pa.schema([("id", pa.string()), ("account_id", pa.string()),
                        ("requested_vnd", pa.int64()), ("reason", pa.string()), ("status", pa.string()),
                        ("idempotency_key", pa.string()), ("updated_at", pa.string())])),
}


def _processed_offsets():
    """Offset lớn nhất đã xử lý mỗi (topic, partition): lấy từ chính bronze (+ quarantine envelope sai)."""
    done = {}
    for name in ("bronze/cdc", "quarantine/cdc"):
        t = c.read_table(name)
        if t is None or t.num_rows == 0:
            continue
        con = duckdb.connect()
        con.register("t", t)
        for topic, part, off in con.execute(
                "SELECT topic, offset_id // 1000000000000, max(offset_id) FROM t GROUP BY 1, 2").fetchall():
            done[(topic, int(part))] = max(done.get((topic, int(part)), -1), int(off))
    return done


def _check_envelope(key_raw, val_raw):
    """-> (row | None, reason | None). Tombstone (value null) là hợp lệ, op='t'."""
    try:
        key = json.loads(key_raw) if key_raw else None
    except Exception:
        return None, "key không phải JSON"
    kid = key.get("id") if isinstance(key, dict) else None
    if not isinstance(kid, str) or not ID_RE.match(kid):
        return None, f"key id sai dạng: {kid!r}"
    if val_raw is None:
        return {"key_id": kid, "op": "t", "after_json": None, "source_ms": None}, None
    try:
        v = json.loads(val_raw)
    except Exception:
        return None, "value không phải JSON"
    if not isinstance(v, dict) or v.get("op") not in ("r", "c", "u", "d"):
        return None, f"op không hợp lệ: {v.get('op') if isinstance(v, dict) else v!r}"
    body = v.get("before") if v["op"] == "d" else v.get("after")
    if not isinstance(body, dict) or body.get("id") != kid:
        return None, "after/before thiếu hoặc id không khớp key"
    src = v.get("source") or {}
    return {"key_id": kid, "op": v["op"], "after_json": json.dumps(body, ensure_ascii=False, sort_keys=True),
            "source_ms": src.get("ts_ms") or v.get("ts_ms")}, None


def _read_kafka(done):
    from confluent_kafka import Consumer, TopicPartition
    cons = Consumer({"bootstrap.servers": c.KAFKA_BOOTSTRAP, "group.id": "pipeline-bronze-unused",
                     "enable.auto.commit": False, "enable.partition.eof": False,
                     "session.timeout.ms": 10000, "socket.timeout.ms": 10000})
    msgs = []
    try:
        md = cons.list_topics(timeout=10)
        tps, ends = [], {}
        for topic in c.CDC_TOPICS:
            tm = md.topics.get(topic)
            if tm is None or tm.error is not None:
                continue
            for p in tm.partitions:
                lo, hi = cons.get_watermark_offsets(TopicPartition(topic, p), timeout=10)
                start = max(lo, done[(topic, p)] - p * PART + 1) if (topic, p) in done else lo
                if start < hi:
                    tps.append(TopicPartition(topic, p, start))
                    ends[(topic, p)] = hi
        if not tps:
            return msgs
        cons.assign(tps)
        deadline, idle = time.time() + 60, 0
        while time.time() < deadline and len(msgs) < 50000:
            m = cons.poll(1.0)
            if m is None:
                idle += 1
                # đã tới cuối mọi partition và yên lặng 2 giây -> dừng (để gom trọn một transaction)
                if idle >= 2 and all(cons.position([TopicPartition(t, p)])[0].offset >= e for (t, p), e in ends.items()):
                    break
                continue
            idle = 0
            if m.error():
                raise c.StepError(f"Kafka: {m.error()}")
            msgs.append((m.topic(), m.partition(), m.offset(), m.key(), m.value()))
    finally:
        cons.close()
    return msgs


def bronze(run_id, airflow_run_id):
    c.ensure_bucket()
    c.heartbeat()
    try:
        done = _processed_offsets()
        msgs = _read_kafka(done)
    except c.StepError:
        raise
    except Exception as e:
        raise c.StepError(f"đọc Kafka lỗi: {e}")
    if not msgs:
        c.G_CDC_DELAY.set(0)
        pending = c.bronze_pending()  # bước sau lỗi hạ tầng lần trước -> chạy lại chuỗi (không áp dụng khi contract 422)
        return {"changed": pending, "rows": 0, "quarantined": 0, "pending": pending}
    c.emit_lineage("START", "bronze", run_id, airflow_run_id, inputs=c.CDC_TOPICS, outputs=["bronze/cdc"])
    try:
        good, bad, now_ms = [], [], int(time.time() * 1000)
        for topic, part, off, k, v in msgs:
            row, reason = _check_envelope(k, v)
            oid = part * PART + off
            if row is None:
                bad.append({"topic": topic, "offset_id": oid, "reason": reason,
                            "raw_key": k.decode("utf-8", "replace") if k else None,
                            "raw_value": v.decode("utf-8", "replace")[:4000] if v else None, "quarantined_ms": now_ms})
            else:
                good.append({"topic": topic, "offset_id": oid, **row})
        if bad:
            c.write_table("quarantine/cdc", pa.Table.from_pylist(bad, schema=QUAR_SCHEMA), mode="append")
            c.CONTRACT_FAIL.labels("envelope").inc(len(bad))
            c.G_QUARANTINE.labels("envelope").set(len(bad))
        if good:
            c.write_table("bronze/cdc", pa.Table.from_pylist(good, schema=BRONZE_SCHEMA), mode="append")
            stamps = [r["source_ms"] for r in good if r["source_ms"]]
            c.G_CDC_DELAY.set(max(0.0, (now_ms - max(stamps)) / 1000.0) if stamps else 0)
            c.put_json("manifests/cdc_delay.json", {"cdc_delay_seconds": c.G_CDC_DELAY._value.get(), "at": c.now_iso()})
    except Exception as e:
        c.emit_lineage("FAIL", "bronze", run_id, airflow_run_id, error=e)
        raise
    c.emit_lineage("COMPLETE", "bronze", run_id, airflow_run_id, inputs=c.CDC_TOPICS, outputs=["bronze/cdc"], row_count=len(good))
    return {"changed": bool(good), "rows": len(good), "quarantined": len(bad)}


def _latest(topic):
    t = c.read_table("bronze/cdc")
    if t is None:
        return []
    con = duckdb.connect()
    con.register("b", t)
    return con.execute(
        """SELECT key_id, op, after_json FROM (
             SELECT *, row_number() OVER (PARTITION BY key_id ORDER BY offset_id DESC) rn
             FROM b WHERE topic = ?) WHERE rn = 1 AND op NOT IN ('d','t')""", [topic]).fetchall()


def silver(run_id, airflow_run_id):
    c.emit_lineage("START", "silver", run_id, airflow_run_id, inputs=["bronze/cdc"], outputs=[f"silver/{n}" for n in SILVER])
    try:
        c.set_progress(inflight_bronze_version=c.table_version("bronze/cdc"))
        changed, total = False, 0
        for name, (topic, schema) in SILVER.items():
            rows = []
            for _k, _op, js in _latest(topic):
                d = json.loads(js)
                rows.append({f.name: (None if d.get(f.name) is None else (int(d[f.name]) if pa.types.is_integer(f.type) else str(d[f.name])))
                             for f in schema})
            new = pa.Table.from_pylist(rows, schema=schema)
            total += new.num_rows
            if not c.same_content(c.read_table(f"silver/{name}"), new):
                c.write_table(f"silver/{name}", new)
                changed = True
    except Exception as e:
        c.emit_lineage("FAIL", "silver", run_id, airflow_run_id, error=e)
        raise
    c.emit_lineage("COMPLETE", "silver", run_id, airflow_run_id, inputs=["bronze/cdc"],
                   outputs=[f"silver/{n}" for n in SILVER], row_count=total)
    return {"changed": changed, "rows": total}
