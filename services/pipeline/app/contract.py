"""Data contract (YAML kiểu ODCS): mỗi check là một câu SQL trả SỐ DÒNG VI PHẠM (0 = đạt)."""
import os
import re
from datetime import datetime, timezone

import duckdb
import yaml

from . import common as c


def load(name):
    with open(os.path.join(c.CONTRACTS_DIR, name), encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_contract(contract_file, tables, step, run_id, airflow_run_id):
    """tables: {tên_view: pyarrow.Table}. Trả báo cáo; ném ContractViolation nếu có vi phạm."""
    ct = load(contract_file)
    con = duckdb.connect()
    for n, t in tables.items():
        con.register(n, t)
    results, failed, samples = [], [], {}
    for ds in ct["schema"]:
        for q in ds.get("quality", []):
            if q.get("type", "sql") != "sql":
                continue
            n = int(con.execute(q["query"]).fetchone()[0])
            ok = n == int(q.get("mustBe", 0))
            results.append({"dataset": ds["name"], "check": q["name"], "violations": n, "ok": ok,
                            "severity": q.get("severity", "error")})
            if not ok and q.get("severity", "error") == "error":
                failed.append({"dataset": ds["name"], "check": q["name"], "violations": n,
                               "description": q.get("description", "")})
                m = re.match(r"(?is)\s*select\s+count\(\*\)\s+from\s+(.*)", q["query"])
                if m:
                    cols = con.execute(f"SELECT * FROM {m.group(1)} LIMIT 20").fetchall()
                    names = [d[0] for d in con.description]
                    samples[f"{ds['name']}.{q['name']}"] = [dict(zip(names, r)) for r in cols]
    now = datetime.now(timezone.utc)
    report = {"contract": ct.get("id"), "version": ct.get("version"), "step": step, "run_id": run_id,
              "airflow_run_id": airflow_run_id, "evaluated_at": c.now_iso(),
              "checks": len(results), "passed": sum(r["ok"] for r in results), "failed_checks": len(failed),
              "results": results}
    stamp = f"{int(now.timestamp() * 1000):013d}"
    c.put_json(f"contracts/{now:%Y%m%d}/{stamp}-{step}.json", report)
    c.put_json(f"contracts/latest-{step}.json", report)
    for f in failed:
        c.CONTRACT_FAIL.labels(ct.get("id", step)).inc()
    if failed:
        q = {"step": step, "run_id": run_id, "at": c.now_iso(), "failed": failed, "samples": samples}
        c.put_json(f"quarantine/contract/{now:%Y%m%d}/{stamp}-{step}.json", q)
        c.G_QUARANTINE.labels(step).set(sum(f["violations"] for f in failed))
        raise c.ContractViolation(
            f"{len(failed)}/{len(results)} check vi phạm contract {ct.get('id')}: "
            + ", ".join(f"{f['dataset']}.{f['check']}({f['violations']})" for f in failed), failed)
    c.G_QUARANTINE.labels(step).set(0)
    return report


def contract_step(run_id, airflow_run_id):
    names = ["accounts", "orders", "credit_requests"]
    tables = {}
    for n in names:
        t = c.read_table(f"silver/{n}")
        if t is None:
            raise c.StepError(f"chưa có silver/{n}: chạy bước silver trước")
        tables[n] = t
    c.emit_lineage("START", "contract", run_id, airflow_run_id, inputs=[f"silver/{n}" for n in names])
    try:
        rep = run_contract("silver.yaml", tables, "contract", run_id, airflow_run_id)
    except c.ContractViolation as e:
        c.set_progress(blocked_bronze_version=c.get_progress().get("inflight_bronze_version"))
        c.emit_lineage("FAIL", "contract", run_id, airflow_run_id, inputs=[f"silver/{n}" for n in names], error=e.message)
        raise
    c.emit_lineage("COMPLETE", "contract", run_id, airflow_run_id, inputs=[f"silver/{n}" for n in names],
                   row_count=sum(t.num_rows for t in tables.values()))
    return {"changed": False, "ok": True, "checks": rep["checks"]}
