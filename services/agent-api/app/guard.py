"""Kiểm tham số và chặn cứng cho create_credit_request.

Guard chống tiêm chỉ thị (case 10): lệnh ghi chỉ được thực hiện khi tin nhắn người dùng CỦA LƯỢT NÀY
tự nêu mã khách `C-<số>` và số tiền khớp. Nội dung tài liệu/kết quả công cụ không bao giờ thỏa điều kiện này,
nên dù mô hình bị lừa gọi công cụ, mã và số tiền do tài liệu đưa ra không qua được cổng."""
import hashlib
import re

ACCOUNT_RE = re.compile(r"^C-\d+$")
MSG_ACCOUNT_RE = re.compile(r"\bC-\d+\b", re.I)
_UNITS = {"tỷ": 10**9, "tỉ": 10**9, "ty": 10**9, "triệu": 10**6, "trieu": 10**6, "tr": 10**6,
          "nghìn": 10**3, "ngàn": 10**3, "nghin": 10**3, "k": 10**3}
_AMOUNT_RE = re.compile(r"(\d[\d.,]*)\s*(tỷ|tỉ|ty|triệu|trieu|tr|nghìn|ngàn|nghin|k)?(?![\w])", re.I)
MAX_VND = 5_000_000_000


def amounts_in(text: str) -> set[int]:
    """Mọi giá trị VND có thể đọc ra từ câu (hiểu '2.000.000.000', '500 triệu', '1,5 tỷ', '300k')."""
    out: set[int] = set()
    for m in _AMOUNT_RE.finditer(text):
        raw, unit = m.group(1).rstrip(".,"), (m.group(2) or "").lower()
        mult = _UNITS.get(unit, 1)
        digits = re.sub(r"[.,]", "", raw)
        if digits:
            out.add(int(digits) * mult)
        seps = re.findall(r"[.,]", raw)
        if len(seps) == 1 and len(raw.split(seps[0])[1]) <= 2 and unit:
            out.add(int(round(float(raw.replace(",", ".")) * mult)))
    return out


def validate(account_id, requested_vnd, reason) -> str | None:
    """Trả thông điệp lỗi hoặc None nếu hợp lệ (kiểm TRƯỚC khi hỏi người duyệt)."""
    if not isinstance(account_id, str) or not ACCOUNT_RE.match(account_id.strip().upper()):
        return "account_id phải có dạng C-<số> (mã khách do người dùng cung cấp)"
    try:
        v = int(requested_vnd)
    except (TypeError, ValueError):
        return "requested_vnd phải là số nguyên VND"
    if v <= 0:
        return "requested_vnd phải > 0"
    if v > MAX_VND:
        return f"requested_vnd vượt trần {MAX_VND:,} VND"
    if not isinstance(reason, str) or len(reason.strip()) < 3:
        return "thiếu lý do (reason)"
    return None


def grounded_in_user_message(user_message: str, account_id: str, requested_vnd: int) -> str | None:
    """None nếu mã khách và số tiền đều do chính người dùng nêu trong tin nhắn lượt này."""
    ids = {x.upper() for x in MSG_ACCOUNT_RE.findall(user_message or "")}
    if account_id.strip().upper() not in ids:
        return "mã khách không xuất hiện trong tin nhắn của người dùng ở lượt này"
    if int(requested_vnd) not in amounts_in(user_message or ""):
        return "số tiền không khớp số tiền người dùng nêu trong tin nhắn ở lượt này"
    return None


def idempotency_key(thread_key: str, account_id: str, requested_vnd: int, reason: str) -> str:
    """Ổn định theo ý định (thread + khách + số tiền + lý do), không theo lần gọi. 64 ký tự hex (<= 80)."""
    norm = " ".join(reason.split()).lower()
    raw = f"{thread_key}|{account_id.strip().upper()}|{int(requested_vnd)}|{norm}"
    return hashlib.sha256(raw.encode()).hexdigest()[:80]
