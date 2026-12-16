#!/usr/bin/env python3
"""Bo sinh du lieu nguon CRM/ERP, co tinh xac dinh: cung DATA_SEED -> cung bytes.

Chi dung stdlib. Dau ra: accounts.csv, orders.csv, credit_requests.csv (LF, UTF-8) + in sha256 tung bang.
Moc thoi gian co dinh (BASE_DAY) de khong phu thuoc dong ho may.
"""
import argparse
import csv
import hashlib
import os
import random
from datetime import datetime, timedelta, timezone

M = 1_000_000
CEILING = {"sme": 400 * M, "mid": 2_000 * M, "enterprise": 10_000 * M}
REGIONS = ["Hà Nội", "Hải Phòng", "Đà Nẵng", "Nghệ An", "Khánh Hòa", "TP.HCM", "Bình Dương", "Cần Thơ"]
BASE_DAY = datetime(2026, 12, 10, 8, 0, 0, tzinfo=timezone.utc)  # moc "hien tai" cua du lieu mau

FORMS = ["Công ty TNHH", "Công ty Cổ phần", "Công ty TNHH MTV", "Tập đoàn", "Công ty CP"]
SECTORS = ["Thương mại", "Vận tải", "Xây dựng", "Thực phẩm", "Dệt may", "Cơ khí", "Điện tử", "Logistics",
           "Nông sản", "Thủy sản", "Bao bì", "Nhựa", "Thép", "Du lịch", "Dược phẩm", "Nội thất", "Phân phối",
           "Công nghệ", "Năng lượng", "In ấn"]
BRANDS = ["Hoàng Long", "Minh Phát", "Đại Dương", "Phúc An", "Thành Công", "Bảo Châu", "Kim Ngân", "Việt Tiến",
          "Hưng Thịnh", "An Khang", "Tân Phú", "Long Hải", "Sao Mai", "Thiên Ân", "Gia Bảo", "Hải Đăng",
          "Trường Sơn", "Quang Minh", "Đông Á", "Phương Nam", "Hồng Hà", "Cửu Long", "Tây Đô", "Lam Sơn",
          "Vạn Phúc", "Nam Việt", "Bình Minh", "Thái Dương", "Đức Thành", "Khải Hoàn"]
REASONS = [
    "Mở rộng đơn hàng mùa cao điểm cuối năm",
    "Bổ sung vốn lưu động cho hợp đồng mới",
    "Nhập thêm nguyên vật liệu theo kế hoạch quý",
    "Tăng hạn mức để thanh toán lô hàng xuất khẩu",
    "Mở thêm chi nhánh phân phối khu vực",
    "Đầu tư dây chuyền đóng gói mới",
    "Chuẩn bị hàng cho chương trình khuyến mãi",
    "Đáp ứng hợp đồng khung với đối tác lớn",
]


def ts(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S+00")


def request_id(key):
    # Cung cong thuc voi mcp-actions (docs/CONTRACTS.md muc 4)
    return "R-" + str(int(hashlib.sha256(key.encode()).hexdigest(), 16) % 100000000).zfill(8)


def gen(seed, n_acc=240, n_ord=2400, n_req=320):
    rnd = random.Random(seed)
    names, accounts = set(), []
    for i in range(n_acc):
        while True:
            name = "%s %s %s" % (FORMS[rnd.randrange(len(FORMS))], SECTORS[rnd.randrange(len(SECTORS))],
                                 BRANDS[rnd.randrange(len(BRANDS))])
            if name not in names:
                names.add(name)
                break
        r = rnd.randrange(100)
        seg = "sme" if r < 60 else ("mid" if r < 88 else "enterprise")
        r = rnd.randrange(100)
        status = "active" if r < 82 else ("paused" if r < 92 else "pending")
        lo, hi = {"sme": (50, 400), "mid": (400, 2000), "enterprise": (2000, 10000)}[seg]
        credit = rnd.randrange(lo, hi + 1) * M
        if rnd.randrange(100) < 4:
            credit = CEILING[seg]  # mot it khach sat tran
        upd = BASE_DAY - timedelta(days=rnd.randrange(30, 400), minutes=rnd.randrange(1440))
        accounts.append(["C-%d" % (1001 + i), name, REGIONS[rnd.randrange(8)], seg, status, credit, ts(upd)])

    orders = []
    for i in range(n_ord):
        a = accounts[rnd.randrange(n_acc)]
        seg = a[3]
        lo, hi = {"sme": (2, 60), "mid": (20, 400), "enterprise": (100, 2000)}[seg]
        r = rnd.randrange(100)
        status = "draft" if r < 22 else ("confirmed" if r < 50 else "paid")
        # don trong 120 ngay gan nhat de co du don paid trong cua so 90 ngay
        upd = BASE_DAY - timedelta(days=rnd.randrange(0, 120), minutes=rnd.randrange(1440))
        orders.append(["O-%d" % (100001 + i), a[0], rnd.randrange(lo, hi + 1) * M, status, ts(upd)])

    reqs, used = [], set()
    for i in range(n_req):
        while True:
            a = accounts[rnd.randrange(n_acc)]
            head = (CEILING[a[3]] - a[5]) // M
            if head >= 1:
                break
        cap = max(1, min(head, a[5] // M * 20 // 100))  # toi da 20% han muc (DOC-CREDIT-01)
        amount = rnd.randrange(1, cap + 1) * M
        r = rnd.randrange(100)
        status = "submitted" if r < 35 else ("approved" if r < 70 else "rejected")
        key = "seed-%d" % (i + 1)
        rid = request_id(key)
        assert rid not in used, "trung request_id"
        used.add(rid)
        upd = BASE_DAY - timedelta(days=rnd.randrange(0, 90), minutes=rnd.randrange(1440))
        reqs.append([rid, a[0], amount, REASONS[rnd.randrange(len(REASONS))], status, key, ts(upd)])
    reqs.sort(key=lambda x: x[0])
    return {
        "accounts": (["id", "display_name", "region", "segment", "status", "credit_vnd", "updated_at"], accounts),
        "orders": (["id", "account_id", "amount_vnd", "status", "updated_at"], orders),
        "credit_requests": (["id", "account_id", "requested_vnd", "reason", "status", "idempotency_key", "updated_at"], reqs),
    }


def write(out, tables):
    os.makedirs(out, exist_ok=True)
    sums = {}
    for name, (cols, rows) in tables.items():
        path = os.path.join(out, name + ".csv")
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(cols)
            w.writerows(rows)
        with open(path, "rb") as f:
            sums[name] = (len(rows), hashlib.sha256(f.read()).hexdigest())
    return sums


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "generated"))
    ap.add_argument("--seed", type=int, default=int(os.environ.get("DATA_SEED", "28")))
    a = ap.parse_args()
    sums = write(a.out, gen(a.seed))
    print("seed=%d" % a.seed)
    for k, (n, h) in sums.items():
        print("%-16s rows=%-5d sha256=%s" % (k, n, h))
