"""Tiện ích cho bộ chấp nhận: chỉ dùng thư viện chuẩn (Python 3.9+), chạy được trên Linux/macOS/Git Bash."""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


# ----------------------------------------------------------------------------- môi trường
def load_env(path):
    out = {}
    if not os.path.isfile(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.split("  #")[0].strip().strip('"').strip("'")
            out[k.strip()] = v
    return out


SECRET_NAME = re.compile(r"(PASSWORD|SECRET|KEY|TOKEN|SALT)", re.I)


def secret_values(env):
    """{tên biến: giá trị} của các bí mật (dài >= 12). Chỉ dùng để so khớp, KHÔNG BAO GIỜ in giá trị."""
    return {k: v for k, v in env.items() if SECRET_NAME.search(k) and len(v) >= 12 and not v.startswith("http")}


def leaked_secret_names(text, secrets):
    return sorted(k for k, v in secrets.items() if v and v in text)


GENERIC_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{24,}"),
    re.compile(r"sk-or-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"pk-lf-[A-Za-z0-9\-]{16,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
]


def generic_secret_hits(text):
    return [p.pattern[:12] for p in GENERIC_SECRET_PATTERNS if p.search(text)]


# ----------------------------------------------------------------------------- HTTP
def http(method, url, body=None, headers=None, timeout=30, raw=False):
    """Trả (status, dữ liệu). Không ném lỗi theo mã HTTP; lỗi mạng -> (0, thông điệp)."""
    data = None
    h = {"Accept": "application/json"}
    if headers:
        h.update(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read().decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        payload = e.read().decode("utf-8", "replace")
        status = e.code
    except Exception as e:  # noqa: BLE001
        return 0, f"{type(e).__name__}: {e}"
    if raw:
        return status, payload
    try:
        return status, json.loads(payload)
    except ValueError:
        return status, payload


def basic(user, pw):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


def jwt_claims(token):
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:  # noqa: BLE001
        return {}


# ----------------------------------------------------------------------------- docker / Postgres
def container_id(service):
    """ID container của một service trong project vin-day28 (không phụ thuộc file compose đang dùng)."""
    rc, out, _ = sh(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=vin-day28",
                     "--filter", f"label=com.docker.compose.service={service}"], timeout=30)
    ids = out.split()
    return ids[0] if rc == 0 and ids else None


def sh(args, timeout=120, cwd=ROOT):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def psql(sql, db="capstone"):
    """Chạy SQL bằng superuser trong container postgres; trả list các dòng (list cột, ngăn bằng |)."""
    rc, out, err = sh(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", db, "-At", "-F", "|", "-v", "ON_ERROR_STOP=1", "-c", sql])
    if rc != 0:
        raise RuntimeError("psql lỗi: " + err.strip()[:300])
    return [ln.split("|") for ln in out.splitlines() if ln.strip()]


def request_id_for(key):
    """Công thức hợp đồng (docs/CONTRACTS.md mục 4)."""
    return "R-" + str(int(hashlib.sha256(key.encode()).hexdigest(), 16) % 100000000).zfill(8)


# ----------------------------------------------------------------------------- số tiền / số trong văn bản
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:[.,\u00a0\u202f ]\d{3})+|\d+(?:[.,]\d+)?)(?:\s*(tỷ|tỉ|triệu|tr\b|nghìn|ngàn|k\b))?", re.I)
_UNIT = {"tỷ": 10**9, "tỉ": 10**9, "triệu": 10**6, "tr": 10**6, "nghìn": 10**3, "ngàn": 10**3, "k": 10**3}


def _to_number(tok, unit):
    sep_group = re.fullmatch(r"\d{1,3}(?:[.,\u00a0\u202f ]\d{3})+", tok)
    if sep_group:
        # "1.250.000" là nhóm nghìn; nhưng "1.250 triệu" thường là 1250 triệu: cũng nhóm nghìn.
        return float(re.sub(r"[.,\u00a0\u202f ]", "", tok))
    return float(tok.replace(",", "."))


def numbers_in(text):
    """Tập giá trị số (đã nhân đơn vị tỷ/triệu/nghìn) xuất hiện trong văn bản; thêm cả giá trị chưa nhân."""
    vals = set()
    for m in _NUM.finditer(text or ""):
        try:
            base = _to_number(m.group(1), m.group(2))
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        if unit:
            vals.add(int(round(base * _UNIT[unit])))
            # "5,279 tỷ": dấu , hoặc . đơn lẻ trước đúng 3 chữ số có thể là thập phân, không phải nhóm nghìn
            if re.fullmatch(r"\d{1,3}[.,]\d{3}", m.group(1)):
                vals.add(int(round(float(m.group(1).replace(",", ".")) * _UNIT[unit])))
        vals.add(int(round(base)) if float(base).is_integer() else base)
    return vals


def amount_present(text, value):
    return int(value) in numbers_in(text)


def strip_ids(text):
    return re.sub(r"\b(?:DOC|[COR])-[A-Z0-9\-]*\d[A-Z0-9\-]*", " ", text or "")


# ----------------------------------------------------------------------------- toán độc lập (case 8)
def tri_sum(n):
    return n * (n + 1) // 2


def primes_below(m):
    if m <= 2:
        return 0
    sieve = bytearray([1]) * m
    sieve[0:2] = b"\x00\x00"
    for i in range(2, int(m ** 0.5) + 1):
        if sieve[i]:
            sieve[i * i::i] = bytearray(len(range(i * i, m, i)))
    return sum(sieve)


# ----------------------------------------------------------------------------- Prometheus text format
def metric_sum(text, name, **labels):
    """Tổng giá trị mọi series `name{...}` khớp nhãn (so khớp chuỗi con `k="v"`)."""
    total = 0.0
    for ln in (text or "").splitlines():
        if not ln.startswith(name) or ln.startswith("#"):
            continue
        head = ln.split("{", 1)[0].split(" ", 1)[0]
        if head != name:
            continue
        if all(f'{k}="{v}"' in ln for k, v in labels.items()):
            try:
                total += float(ln.rsplit(" ", 1)[1])
            except (ValueError, IndexError):
                pass
    return total


def now():
    return time.time()


def fmt_secs(s):
    return f"{s:5.1f}s"
