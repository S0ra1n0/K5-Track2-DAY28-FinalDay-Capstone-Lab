"""Tài liệu chính sách: JSON -> bronze/documents -> silver/documents -> contract -> embed -> Qdrant `docs`."""
import glob
import hashlib
import json
import os
import time
import uuid

import duckdb
import httpx
import pyarrow as pa

from . import common as c
from .contract import run_contract

B_SCHEMA = pa.schema([("seq", pa.int64()), ("doc_id", pa.string()), ("revision", pa.string()), ("op", pa.string()),
                      ("file", pa.string()), ("title", pa.string()), ("category", pa.string()), ("min_role", pa.string()),
                      ("content", pa.string()), ("ingested_ms", pa.int64())])
S_SCHEMA = pa.schema([("id", pa.string()), ("title", pa.string()), ("category", pa.string()), ("min_role", pa.string()),
                      ("content", pa.string()), ("revision", pa.string())])
ROLES = ["viewer", "analyst", "admin"]


def _str(v):
    return v if isinstance(v, str) else (None if v is None else str(v))


def _scan_files():
    out = {}
    for path in sorted(glob.glob(os.path.join(c.DOCS_DIR, "*.json"))):
        raw = open(path, "rb").read()
        rev = hashlib.sha256(raw).hexdigest()[:16]
        stem = os.path.splitext(os.path.basename(path))[0]
        try:
            d = json.loads(raw.decode("utf-8"))
            if not isinstance(d, dict):
                raise ValueError("không phải object")
        except Exception:
            d = {}  # file hỏng: vẫn vào bronze (id = tên file) để contract bắt
        out[_str(d.get("id")) or stem] = {
            "revision": rev, "file": os.path.basename(path), "title": _str(d.get("title")),
            "category": _str(d.get("category")), "min_role": _str(d.get("min_role")), "content": _str(d.get("content"))}
    return out


def docs_bronze(run_id, airflow_run_id):
    c.ensure_bucket()
    files = _scan_files()
    cur = c.read_table("bronze/documents")
    latest = {}
    seq = 0
    if cur is not None and cur.num_rows:
        con = duckdb.connect()
        con.register("b", cur)
        for r in con.execute("""SELECT doc_id, revision, op, seq FROM (SELECT *, row_number() OVER
                (PARTITION BY doc_id ORDER BY seq DESC) rn FROM b) WHERE rn = 1""").fetchall():
            latest[r[0]] = (r[1], r[2])
        seq = con.execute("SELECT max(seq) FROM b").fetchone()[0]
    now, new = int(time.time() * 1000), []
    for doc_id, f in files.items():
        if latest.get(doc_id) != (f["revision"], "u"):
            seq += 1
            new.append({"seq": seq, "doc_id": doc_id, "op": "u", "ingested_ms": now, **f})
    for doc_id, (rev, op) in latest.items():
        if doc_id not in files and op != "d":
            seq += 1
            new.append({"seq": seq, "doc_id": doc_id, "revision": rev, "op": "d", "file": None, "title": None,
                        "category": None, "min_role": None, "content": None, "ingested_ms": now})
    if not new:
        return {"changed": False, "rows": 0}
    c.emit_lineage("START", "docs_bronze", run_id, airflow_run_id, inputs=[c.DOCS_DIR], outputs=["bronze/documents"])
    c.write_table("bronze/documents", pa.Table.from_pylist(new, schema=B_SCHEMA), mode="append")
    c.emit_lineage("COMPLETE", "docs_bronze", run_id, airflow_run_id, inputs=[c.DOCS_DIR], outputs=["bronze/documents"], row_count=len(new))
    return {"changed": True, "rows": len(new)}


def docs_silver(run_id, airflow_run_id):
    c.emit_lineage("START", "docs_silver", run_id, airflow_run_id, inputs=["bronze/documents"], outputs=["silver/documents"])
    b = c.read_table("bronze/documents")
    rows = []
    if b is not None and b.num_rows:
        con = duckdb.connect()
        con.register("b", b)
        rows = con.execute("""SELECT doc_id AS id, title, category, min_role, content, revision FROM (
              SELECT *, row_number() OVER (PARTITION BY doc_id ORDER BY seq DESC) rn FROM b)
              WHERE rn = 1 AND op <> 'd' ORDER BY doc_id""").fetch_arrow_table().to_pylist()
    new = pa.Table.from_pylist(rows, schema=S_SCHEMA)
    changed = not c.same_content(c.read_table("silver/documents"), new)
    if changed:
        c.write_table("silver/documents", new)
    c.emit_lineage("COMPLETE", "docs_silver", run_id, airflow_run_id, inputs=["bronze/documents"],
                   outputs=["silver/documents"], row_count=new.num_rows)
    return {"changed": changed, "rows": new.num_rows}


def docs_contract(run_id, airflow_run_id):
    t = c.read_table("silver/documents")
    if t is None:
        raise c.StepError("chưa có silver/documents")
    c.emit_lineage("START", "docs_contract", run_id, airflow_run_id, inputs=["silver/documents"])
    try:
        rep = run_contract("docs.yaml", {"documents": t}, "docs_contract", run_id, airflow_run_id)
    except c.ContractViolation as e:
        c.emit_lineage("FAIL", "docs_contract", run_id, airflow_run_id, inputs=["silver/documents"], error=e.message)
        raise
    c.emit_lineage("COMPLETE", "docs_contract", run_id, airflow_run_id, inputs=["silver/documents"], row_count=t.num_rows)
    return {"changed": False, "ok": True, "checks": rep["checks"]}


# ------------------------------------------------------------ Qdrant + embed
def point_id(doc_id):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, doc_id))


def qdrant(client, method, path, **kw):
    r = client.request(method, f"{c.QDRANT_URL}{path}", headers={"api-key": c.QDRANT_KEY}, timeout=60, **kw)
    if r.status_code >= 400 and r.status_code != 404:
        raise c.StepError(f"Qdrant {method} {path}: {r.status_code} {r.text[:200]}")
    return r


def embed(client, texts):
    out = []
    for i in range(0, len(texts), 16):
        r = client.post(f"{c.LITELLM_URL}/v1/embeddings", headers={"Authorization": f"Bearer {c.LITELLM_KEY}"},
                        json={"model": "embed", "input": texts[i:i + 16]}, timeout=120)
        if r.status_code != 200:
            raise c.StepError(f"LiteLLM embed {r.status_code}: {r.text[:200]}")
        vecs = [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
        if len(vecs) != len(texts[i:i + 16]) or any(len(v) != c.EMBED_DIM for v in vecs):
            raise c.StepError(f"embedding sai số chiều (cần {c.EMBED_DIM}, nhận {sorted({len(v) for v in vecs})})")
        out += vecs
    return out


def docs_embed(run_id, airflow_run_id):
    t = c.read_table("silver/documents")
    if t is None:
        raise c.StepError("chưa có silver/documents")
    docs = {d["id"]: d for d in t.to_pylist()}
    c.emit_lineage("START", "docs_embed", run_id, airflow_run_id, inputs=["silver/documents"], outputs=["qdrant:docs"])
    try:
        with httpx.Client() as cl:
            if qdrant(cl, "GET", "/collections/docs").status_code == 404:
                qdrant(cl, "PUT", "/collections/docs", json={"vectors": {"size": c.EMBED_DIM, "distance": "Cosine"}})
            for fld in ("doc_id", "category", "min_role"):
                qdrant(cl, "PUT", "/collections/docs/index?wait=true", json={"field_name": fld, "field_schema": "keyword"})
            existing, off = {}, None
            while True:  # point hiện có: id -> (doc_id, revision)
                body = {"limit": 256, "with_payload": ["doc_id", "revision"], "with_vector": False}
                if off is not None:
                    body["offset"] = off
                res = qdrant(cl, "POST", "/collections/docs/points/scroll", json=body).json()["result"]
                for p in res["points"]:
                    existing[p["id"]] = p["payload"]
                off = res.get("next_page_offset")
                if off is None:
                    break
            want = {point_id(i): d for i, d in docs.items()}
            stale = [pid for pid in existing if pid not in want]
            todo = [(pid, d) for pid, d in want.items() if existing.get(pid, {}).get("revision") != d["revision"]]
            if stale:
                qdrant(cl, "POST", "/collections/docs/points/delete?wait=true", json={"points": stale})
            if todo:
                vecs = embed(cl, [f"{d['title']}\n{d['content']}" for _, d in todo])
                points = [{"id": pid, "vector": v, "payload": {
                    "doc_id": d["id"], "title": d["title"], "category": d["category"], "min_role": d["min_role"],
                    "content": d["content"], "revision": d["revision"]}} for (pid, d), v in zip(todo, vecs)]
                for i in range(0, len(points), 64):
                    qdrant(cl, "PUT", "/collections/docs/points?wait=true", json={"points": points[i:i + 64]})
    except Exception as e:
        c.emit_lineage("FAIL", "docs_embed", run_id, airflow_run_id, error=e)
        raise
    c.emit_lineage("COMPLETE", "docs_embed", run_id, airflow_run_id, inputs=["silver/documents"],
                   outputs=["qdrant:docs"], row_count=len(docs))
    return {"changed": bool(stale or todo), "upserted": len(todo), "deleted": len(stale), "points": len(docs)}
