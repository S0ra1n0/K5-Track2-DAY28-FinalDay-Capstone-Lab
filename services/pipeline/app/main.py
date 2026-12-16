"""pipeline: FastAPI (bearer PIPELINE_TOKEN) cho các bước lakehouse và tài liệu."""
import hmac
import logging
import os
import threading

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import cdc, contract, docs, gold
from . import common as c

log = logging.getLogger("pipeline")
logging.basicConfig(level=logging.INFO)
TOKEN = os.environ.get("PIPELINE_TOKEN", "")
app = FastAPI(title="vin-day28 pipeline")

STEPS = {
    "bronze": ("cdc", cdc.bronze), "silver": ("cdc", cdc.silver), "contract": ("cdc", contract.contract_step),
    "gold": ("cdc", gold.gold), "publish": ("cdc", gold.publish),
    "docs_bronze": ("docs", docs.docs_bronze), "docs_silver": ("docs", docs.docs_silver),
    "docs_contract": ("docs", docs.docs_contract), "docs_embed": ("docs", docs.docs_embed),
}


for _s in STEPS:  # khởi tạo mọi step x outcome = 0 để rate() có chuỗi ngay từ đầu
    for _o in ("ok", "contract_violation", "error"):
        c.STEPS.labels(_s, _o)


@app.on_event("startup")
def _startup():
    if not TOKEN:
        raise RuntimeError("PIPELINE_TOKEN trống")

    def warm():
        try:
            c.ensure_bucket()
            gold.load_gauges()
        except Exception as e:  # MinIO chưa sẵn sàng: bước đầu tiên sẽ tự tạo bucket
            log.warning("khởi động: %s", e)
    threading.Thread(target=warm, daemon=True).start()


def auth(authorization: str = Header(default="")):
    scheme, _, tok = authorization.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(tok.encode(), TOKEN.encode()):
        raise HTTPException(401, "thiếu hoặc sai bearer token")


class StepBody(BaseModel):
    airflow_run_id: str = "manual"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/steps/{step}", dependencies=[Depends(auth)])
def run_step(step: str, body: StepBody):
    if step not in STEPS:
        raise HTTPException(404, f"bước lạ: {step}")
    chain, fn = STEPS[step]
    run_id = c.new_run()
    with c.LOCKS[chain]:
        try:
            out = fn(run_id, body.airflow_run_id)
        except c.ContractViolation as e:
            c.STEPS.labels(step, "contract_violation").inc()
            return JSONResponse(status_code=422, content={"step": step, "message": e.message, "failed": e.failed})
        except c.StepError as e:
            c.STEPS.labels(step, "error").inc()
            log.error("%s: %s", step, e)
            return JSONResponse(status_code=502, content={"step": step, "message": str(e)})
        except Exception as e:
            c.STEPS.labels(step, "error").inc()
            log.exception("%s lỗi", step)
            return JSONResponse(status_code=500, content={"step": step, "message": f"{type(e).__name__}: {e}"})
    c.STEPS.labels(step, "ok").inc()
    return {"step": step, "run_id": run_id, **out}


def _published():
    m = gold.manifest()
    if not m:
        raise HTTPException(404, "chưa công bố phiên bản Gold nào")
    return m


@app.get("/publication", dependencies=[Depends(auth)])
def publication():
    m = _published()
    return {"gold_version": m["gold_version"], "published_at": m["published_at"],
            "cdc_delay_seconds": m.get("cdc_delay_seconds", 0.0), "region_summary_version": m.get("region_summary_version")}


@app.get("/facts/{account_id}", dependencies=[Depends(auth)])
def facts(account_id: str):
    m = _published()
    for r in gold.facts_at(m["gold_version"]):
        if r["account_id"] == account_id:
            return {"gold_version": m["gold_version"], **r}
    raise HTTPException(404, f"không có khách {account_id} trong Gold v{m['gold_version']}")


@app.get("/gold/region_summary", dependencies=[Depends(auth)])
def region_summary():
    m = _published()
    t = c.read_table("gold/region_summary", m.get("region_summary_version"))
    return {"gold_version": m["gold_version"], "rows": t.to_pylist() if t is not None else []}


@app.get("/tables", dependencies=[Depends(auth)])
def tables():
    out = []
    for n in c.TABLES:
        dt = c.open_table(n)
        if dt is not None:
            out.append({"name": n, "version": dt.version(), "rows": dt.to_pyarrow_dataset().count_rows()})
    return {"tables": out}


@app.get("/lineage/events", dependencies=[Depends(auth)])
def lineage_events(limit: int = 20):
    return {"events": c.recent_lineage(max(1, min(limit, 500)))}
