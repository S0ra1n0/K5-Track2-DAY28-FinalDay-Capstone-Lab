"""Gold (DuckDB trên Silver -> Delta) và publish (một transaction Postgres + manifest)."""
import time

import duckdb
import pyarrow as pa

from . import common as c

# Định nghĩa trong docs/DATA-DECISIONS.md: confirmed_* tính trên đơn confirmed + paid; open_request_count = submitted.
FACTS_SQL = """
SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.status, a.credit_vnd,
       CAST(coalesce(o.n, 0) AS BIGINT) AS confirmed_order_count,
       CAST(coalesce(o.total, 0) AS BIGINT) AS confirmed_total_vnd,
       CAST(coalesce(r.n, 0) AS BIGINT) AS open_request_count
FROM accounts a
LEFT JOIN (SELECT account_id, count(*) n, sum(amount_vnd) total FROM orders
           WHERE status IN ('confirmed','paid') GROUP BY account_id) o ON o.account_id = a.id
LEFT JOIN (SELECT account_id, count(*) n FROM credit_requests
           WHERE status = 'submitted' GROUP BY account_id) r ON r.account_id = a.id
ORDER BY a.id"""
REGION_SQL = """
SELECT region, CAST(count(*) AS BIGINT) AS account_count, CAST(sum(credit_vnd) AS BIGINT) AS total_credit_vnd,
       CAST(sum(confirmed_total_vnd) AS BIGINT) AS confirmed_total_vnd,
       CAST(sum(open_request_count) AS BIGINT) AS open_request_count
FROM facts GROUP BY region ORDER BY region"""


def gold(run_id, airflow_run_id):
    ins = ["silver/accounts", "silver/orders", "silver/credit_requests"]
    outs = ["gold/account_facts", "gold/region_summary"]
    c.emit_lineage("START", "gold", run_id, airflow_run_id, inputs=ins, outputs=outs)
    try:
        con = duckdb.connect()
        for n in ("accounts", "orders", "credit_requests"):
            t = c.read_table(f"silver/{n}")
            if t is None:
                raise c.StepError(f"chưa có silver/{n}")
            con.register(n, t)
        facts = con.execute(FACTS_SQL).fetch_arrow_table()
        con.register("facts", facts)
        region = con.execute(REGION_SQL).fetch_arrow_table()
        changed = False
        if not c.same_content(c.read_table("gold/account_facts"), facts):
            c.write_table("gold/account_facts", facts)
            changed = True
        if not c.same_content(c.read_table("gold/region_summary"), region):
            c.write_table("gold/region_summary", region)
            changed = True
    except Exception as e:
        c.emit_lineage("FAIL", "gold", run_id, airflow_run_id, error=e)
        raise
    c.emit_lineage("COMPLETE", "gold", run_id, airflow_run_id, inputs=ins, outputs=outs, row_count=facts.num_rows)
    return {"changed": changed, "rows": facts.num_rows, "gold_version": c.table_version("gold/account_facts")}


def manifest():
    return c.get_json("manifests/latest.json")


def load_gauges():
    m = manifest()
    if m:
        c.G_VERSION.set(m["gold_version"])
        c.G_PUBLISHED.set(m["published_at_epoch"])
        c.G_CDC_DELAY.set(m.get("cdc_delay_seconds", 0))
    hb = c.get_json("manifests/heartbeat.json")
    if hb:
        c._hb["t"] = hb["bronze_heartbeat"]
        c.G_HEARTBEAT.set(hb["bronze_heartbeat"])


def publish(run_id, airflow_run_id):
    import psycopg
    ins = ["gold/account_facts"]
    c.emit_lineage("START", "publish", run_id, airflow_run_id, inputs=ins, outputs=["serving.account_features"])
    try:
        dt = c.open_table("gold/account_facts")
        if dt is None:
            raise c.StepError("chưa có gold/account_facts")
        v = dt.version()
        facts = dt.to_pyarrow_table().to_pylist()
        rs_version = c.table_version("gold/region_summary")
        prev = manifest()
        pub_at = time.time()
        cols = ["account_id", "display_name", "region", "segment", "credit_vnd", "confirmed_order_count",
                "confirmed_total_vnd", "open_request_count"]
        rows = [tuple(r[k] for k in cols) + (v, pub_at) for r in facts]
        with psycopg.connect(c.PG_DSN) as conn:  # một transaction: commit khi thoát khối, rollback nếu lỗi
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO serving.account_features
                       (account_id, display_name, region, segment, credit_vnd, confirmed_order_count,
                        confirmed_total_vnd, open_request_count, gold_version, published_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s, to_timestamp(%s))
                       ON CONFLICT (account_id) DO UPDATE SET display_name=EXCLUDED.display_name,
                         region=EXCLUDED.region, segment=EXCLUDED.segment, credit_vnd=EXCLUDED.credit_vnd,
                         confirmed_order_count=EXCLUDED.confirmed_order_count,
                         confirmed_total_vnd=EXCLUDED.confirmed_total_vnd,
                         open_request_count=EXCLUDED.open_request_count,
                         gold_version=EXCLUDED.gold_version, published_at=EXCLUDED.published_at""", rows)
                cur.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s))",
                            ([r[0] for r in rows],))
        delay = c.get_json("manifests/cdc_delay.json", {}).get("cdc_delay_seconds", 0.0)
        man = {"gold_version": v, "region_summary_version": rs_version, "published_at": c.now_iso(),
               "published_at_epoch": pub_at, "cdc_delay_seconds": delay, "account_count": len(rows),
               "run_id": run_id, "airflow_run_id": airflow_run_id}
        c.put_json("manifests/latest.json", man)
        c.set_progress(published_bronze_version=c.get_progress().get("inflight_bronze_version"))
        c.G_VERSION.set(v)
        c.G_PUBLISHED.set(pub_at)
    except Exception as e:
        c.emit_lineage("FAIL", "publish", run_id, airflow_run_id, error=e)
        raise
    c.emit_lineage("COMPLETE", "publish", run_id, airflow_run_id, inputs=ins, outputs=["serving.account_features"], row_count=len(rows))
    return {"changed": (prev or {}).get("gold_version") != v, "gold_version": v, "rows": len(rows)}


_cache = {}


def facts_at(version):
    if version not in _cache:
        _cache.clear()
        _cache[version] = c.read_table("gold/account_facts", version).to_pylist()
    return _cache[version]
