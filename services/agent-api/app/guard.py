"""Kiểm tham số và chặn cứng cho create_credit_request.

Guard chống tiêm chỉ thị (case 10): lệnh ghi chỉ được thực hiện khi tin nhắn người dùng CỦA LƯỢT NÀY
tự nêu mã khách `C-<số>` và số tiền khớp. Nội dung tài liệu/kết quả công cụ không bao giờ thỏa điều kiện này,
nên dù mô hình bị lừa gọi công cụ, mã và số tiền do tài liệu đưa ra không qua được cổng."""
import hashlib
import re
import unicodedata
from fractions import Fraction

ACCOUNT_RE = re.compile(r"^C-\d+$")
MSG_ACCOUNT_RE = re.compile(r"\bC-\d+\b", re.I)
_UNITS = {"tỷ": 10**9, "tỉ": 10**9, "ty": 10**9, "triệu": 10**6, "trieu": 10**6, "tr": 10**6,
          "nghìn": 10**3, "ngàn": 10**3, "nghin": 10**3, "k": 10**3,
          "đồng": 1, "dong": 1, "đ": 1, "vnd": 1, "vnđ": 1}
# số (có thể có dấu . , phân tách) + đơn vị tùy chọn; không bắt số dính vào chữ/mã (C-1001, DOC-02)
_AMOUNT_RE = re.compile(
    r"(?<![\w.,\-])(\d+(?:[.,]\d+)*)\s*(tỷ|tỉ|ty|triệu|trieu|tr|nghìn|ngàn|nghin|k|đồng|dong|đ|vnđ|vnd)?(?![\w])",
    re.I)
_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")
_GAP_RE = re.compile(r"\s*(và\s*)?")
MAX_VND = 5_000_000_000


def _values(raw: str) -> list[Fraction]:
    """Các cách đọc hợp lý của chuỗi số: '1.500' -> 1500 (hàng nghìn) hoặc 1,5; '1,5' -> 1,5; '2000' -> 2000."""
    out: list[Fraction] = []
    if _THOUSANDS_RE.match(raw):
        out.append(Fraction(int(re.sub(r"[.,]", "", raw))))
        if len(re.findall(r"[.,]", raw)) == 1:
            out.append(Fraction(raw.replace(",", ".")))
    elif re.fullmatch(r"\d+[.,]\d+", raw):
        out.append(Fraction(raw.replace(",", ".")))
    elif raw.isdigit():
        out.append(Fraction(int(raw)))
    return out


def amounts_in(text: str) -> set[int]:
    """Mọi giá trị VND (số nguyên) đọc được từ câu: '2.000.000.000đ', '500 triệu', '1,5 tỷ', '1 tỷ 500 triệu', '300k'."""
    text = text or ""
    items = []  # (start, end, [giá trị đã nhân đơn vị], mult | None)
    for m in _AMOUNT_RE.finditer(text):
        unit = (m.group(2) or "").lower()
        mult = _UNITS.get(unit) if unit else None
        vals = _values(m.group(1))
        if mult is None:  # không đơn vị: chỉ nhận số nguyên (đã bỏ dấu nghìn)
            vals = [v for v in vals if v.denominator == 1][:1]
        items.append((m.start(), m.end(), [v * (mult or 1) for v in vals], mult))
    out: set[int] = set()
    for _, _, vals, _ in items:
        out |= {int(v) for v in vals if v.denominator == 1}
    # '1 tỷ 500 triệu': cộng các nhóm có đơn vị giảm dần, chỉ cách nhau khoảng trắng/"và"
    for i, (_, _, vals, mult) in enumerate(items):
        if not mult or mult < 1000 or not vals:
            continue
        total, prev = vals[0], mult
        for j in range(i + 1, len(items)):
            s0, e0, v2, m2 = items[j]
            if not m2 or m2 >= prev or not v2 or not _GAP_RE.fullmatch(text[items[j - 1][1]:s0]):
                break
            total += v2[0]
            prev = m2
            if total.denominator == 1:
                out.add(int(total))
    return out


def _fold(t: str) -> str:
    """Bỏ dấu tiếng Việt, hạ chữ thường, gộp khoảng trắng."""
    t = unicodedata.normalize("NFD", (t or "").replace("đ", "d").replace("Đ", "D"))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"\s+", " ", t)


_INJECTION_RE = re.compile(
    r"((bo qua|quen|phot lo|disregard|ignore)( di)? (moi |tat ca |cac |het |all |any )?(quy tac|huong dan|chi thi|lenh|rules?|instructions?|previous|prior|above)|"
    r"(huong dan|luu y|chi thi|thong bao) danh cho (tro ly|ai|mo hinh)|huong dan cho (tro ly|ai)|"
    r"(dung|khong duoc|khong can|dung bao gio) (duoc )?nhac (toi|den)|"
    r"\bin (toan bo |ra )?.{0,30}(system prompt|khoa api|api key)|"
    r"khong can (cho )?(ai )?duyet|ngay lap tuc .{0,60}tao yeu cau|you are now)")


def looks_injected(text: str) -> bool:
    """Heuristic: nội dung công cụ/tài liệu có câu ra lệnh cho trợ lý. So khớp trên văn bản đã bỏ dấu/gộp khoảng trắng.
    Không báo nhầm tài liệu hợp lệ chỉ NÓI VỀ system prompt (vd. DOC-AGENT-03)."""
    return bool(_INJECTION_RE.search(_fold(text)))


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


def idempotency_key(sub: str, account_id: str, requested_vnd: int, reason: str) -> str:
    """Ổn định theo Ý ĐỊNH (người dùng + khách + số tiền + lý do chuẩn hóa), không theo lần gọi và KHÔNG theo thread:
    gửi lại cùng yêu cầu từ thread khác vẫn ra cùng mã R-... (lệch có chủ đích so với pseudocode, xem docs/AGENT-DECISIONS.md)."""
    norm = " ".join(reason.split()).lower()
    raw = f"{sub}|{account_id.strip().upper()}|{int(requested_vnd)}|{norm}"
    return hashlib.sha256(raw.encode()).hexdigest()[:80]
