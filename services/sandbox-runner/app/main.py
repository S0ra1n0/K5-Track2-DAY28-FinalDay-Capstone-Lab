"""sandbox-runner: chạy mã Python của người dùng trong container tạm đã cứng hóa.

Người gọi chỉ đưa được `code`. Image, mạng, mount, giới hạn đều cố định ở đây.
"""
import hmac
import os
import threading
import time

import docker
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, Field

IMAGE = os.environ.get("SANDBOX_IMAGE", "vin-day28/sandbox:1")
TOKEN = os.environ.get("SANDBOX_TOKEN", "")
TIMEOUT_S = float(os.environ.get("SANDBOX_TIMEOUT_S", "10"))
MEM = os.environ.get("SANDBOX_MEM", "128m")
PIDS = int(os.environ.get("SANDBOX_PIDS", "64"))
NANO_CPUS = int(float(os.environ.get("SANDBOX_CPUS", "0.5")) * 1e9)
RUNTIME = os.environ.get("SANDBOX_RUNTIME") or None  # "runsc" nếu máy có gVisor; mặc định runc
MAX_CONCURRENT = int(os.environ.get("SANDBOX_MAX_CONCURRENT", "2"))
OUT_MAX, ERR_MAX = 4000, 2000
LABEL = {"vin-day28.sandbox": "1"}

RUNS = Counter("day28_sandbox_runs_total", "Số lần chạy sandbox", ["outcome"])
app = FastAPI(title="sandbox-runner")
_slots = threading.BoundedSemaphore(MAX_CONCURRENT)
_client = None


def client():
    global _client
    if _client is None:
        _client = docker.from_env()
    return _client


def auth(authorization: str = Header(default="")):
    scheme, _, tok = authorization.partition(" ")
    ok = bool(TOKEN) and scheme.lower() == "bearer" and hmac.compare_digest(tok.encode(), TOKEN.encode())
    if not ok:
        raise HTTPException(401, "unauthorized")


class RunIn(BaseModel):
    code: str = Field(min_length=1, max_length=8000)


def _hardened(command: list[str], mem: str = MEM):
    """Mọi tham số bảo mật nằm ở đây, không nhận từ người gọi."""
    return dict(
        image=IMAGE,
        command=command,
        detach=True,
        network_mode="none",
        read_only=True,
        cap_drop=["ALL"],
        security_opt=["no-new-privileges"],
        user="65534:65534",
        pids_limit=PIDS,
        mem_limit=mem,
        memswap_limit=mem,  # = mem_limit: không cho dùng swap
        nano_cpus=NANO_CPUS,
        tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
        working_dir="/tmp",
        environment={"PYTHONDONTWRITEBYTECODE": "1", "HOME": "/tmp"},
        labels=LABEL,
        runtime=RUNTIME,
        privileged=False,
        log_config=docker.types.LogConfig(type="json-file", config={"max-size": "1m", "max-file": "1"}),
    )


def _trim(b: bytes, n: int) -> str:
    s = b.decode("utf-8", "replace")
    return s if len(s) <= n else s[:n] + f"\n...[cắt bớt, tổng {len(s)} ký tự]"


def _run(command: list[str]) -> dict:
    t0 = time.monotonic()
    c = None
    try:
        kw = _hardened(command)
        kw.pop("detach")  # create() không nhận detach
        c = client().containers.create(**kw)
        c.start()
        timed_out = False
        try:
            res = c.wait(timeout=TIMEOUT_S)
            exit_code = int(res.get("StatusCode", -1))
        except Exception:  # hết hạn (ReadTimeout/ConnectionError của requests)
            timed_out = True
            try:
                c.kill()
            except Exception:
                pass
            exit_code = 137
        c.reload()
        state = c.attrs.get("State", {})
        oom = bool(state.get("OOMKilled"))
        runtime = c.attrs.get("HostConfig", {}).get("Runtime") or "runc"
        out = _trim(c.logs(stdout=True, stderr=False), OUT_MAX)
        err = _trim(c.logs(stdout=False, stderr=True), ERR_MAX)
        return dict(exit_code=exit_code, timed_out=timed_out, stdout=out, stderr=err, oom_killed=oom,
                    runtime=runtime, seconds=round(time.monotonic() - t0, 3))
    finally:
        if c is not None:  # luôn xóa
            try:
                c.remove(force=True)
            except Exception:
                pass


@app.get("/health")
def health():
    try:
        client().ping()
        client().images.get(IMAGE)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"docker/image chưa sẵn sàng: {type(e).__name__}")
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/run", dependencies=[Depends(auth)])
def run(body: RunIn):
    if not _slots.acquire(timeout=5):
        RUNS.labels("busy").inc()
        raise HTTPException(429, "sandbox đang bận")
    try:
        r = _run(["python", "-I", "-c", body.code])
    except Exception as e:  # noqa: BLE001
        RUNS.labels("error").inc()
        raise HTTPException(502, f"không chạy được container: {type(e).__name__}")
    finally:
        _slots.release()
    RUNS.labels("timeout" if r["timed_out"] else "ok" if r["exit_code"] == 0 else "error").inc()
    return r


@app.get("/probe", dependencies=[Depends(auth)])
def probe():
    r = _run(["uname", "-r"])
    return {"kernel": r["stdout"].strip(), "runtime": r["runtime"]}
