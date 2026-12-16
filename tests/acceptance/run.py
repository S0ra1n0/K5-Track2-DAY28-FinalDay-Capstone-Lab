#!/usr/bin/env python3
"""Bộ chấp nhận `make test`: 10 case gọi POST /chat thật, mỗi case assert 3 nguồn (tool_calls, câu trả lời so với sự thật
đọc độc lập, tác dụng phụ Postgres/Langfuse/metrics), cộng kiểm trace Langfuse theo sessionId và quét log agent-api.
Thoát mã != 0 nếu có assert rớt.

  python3 tests/acceptance/run.py [--only 1,4] [--seed N] [--skip-restart] [--dry-run] [-v]
"""
import argparse
import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cases as C  # noqa: E402
import helpers as H  # noqa: E402
from framework import Case, CaseAbort, Ctx  # noqa: E402


# ----------------------------------------------------------------------------- kiểm Langfuse theo sessionId
def langfuse_phase(ctx, results):
    """Trace `agent-chat` với sessionId=<user>:<thread>, có span cho từng công cụ đã gọi. Langfuse nhận bất đồng bộ nên chờ."""
    pending = []
    for c in results:
        for sub, tid, tools in c.sessions:
            pending.append((c, f"{sub}:{tid}", sorted(set(tools))))
    deadline = time.time() + ctx.langfuse_wait
    done = {}
    while pending and time.time() < deadline:
        for item in list(pending):
            c, sid, tools = item
            traces = ctx.lf_traces(sid)
            if traces is None:
                done[sid] = (False, "API Langfuse không trả 200 (khóa/dịch vụ?)")
                pending.remove(item)
                continue
            named = [t for t in traces if t.get("name") == "agent-chat"]
            if not named:
                continue
            names = []
            for t in named:
                names += [o.get("name", "") for o in (ctx.lf_trace(t["id"]).get("observations") or [])]
            missing = [x for x in tools if not any(x in n for n in names)]
            if missing and time.time() < deadline - 3:
                continue  # có thể worker chưa ghi hết span
            done[sid] = (not missing, f"{len(named)} trace agent-chat, {len(names)} observation" + (f", thiếu span cho {missing}" if missing else ""))
            pending.remove(item)
        if pending:
            time.sleep(3)
    for c, sid, _ in pending:
        done[sid] = (False, "không thấy trace agent-chat sau %ds" % ctx.langfuse_wait)
    for c in results:
        for sub, tid, _ in c.sessions:
            ok, detail = done.get(f"{sub}:{tid}", (False, "chưa kiểm"))
            c.check("side_effect", f"Langfuse trace sessionId={sub}:{tid[:8]}…", ok, detail)


def global_checks(ctx):
    """Kiểm cấp toàn lần chạy (không thuộc case nào): log không lộ khóa, trace LiteLLM riêng."""
    g = Case(0, "global")
    cid = H.container_id("agent-api")
    rc, out, err = H.sh(["docker", "logs", "--since", ctx.start_iso, cid], timeout=120) if cid else (1, "", "không thấy container agent-api")
    if rc != 0:
        g.check("side_effect", "đọc log agent-api", False, err.strip()[:160])
    else:
        text = out + err
        names = H.leaked_secret_names(text, ctx.secrets)
        gen = H.generic_secret_hits(text)
        g.check("side_effect", f"log agent-api ({len(text.splitlines())} dòng) không chứa khóa", not names and not gen, f"trùng biến: {names} mẫu: {gen}")
    st, res = H.http("GET", f"{ctx.langfuse}/api/public/traces?limit=100", headers=ctx.lf_auth(), timeout=20)
    names = {t.get("name") for t in (res.get("data") or [])} if st == 200 and isinstance(res, dict) else set()
    g.check("side_effect", "Langfuse có trace riêng của LiteLLM", any("litellm" in (n or "").lower() for n in names), f"tên trace thấy: {sorted(n for n in names if n)[:6]}", hard=False)
    return g


# ----------------------------------------------------------------------------- dry-run / tự kiểm hàm
def selftest():
    assert H.amount_present("Hạn mức là 1.200.000.000 đồng", 1_200_000_000)
    assert H.amount_present("Hạn mức 1,2 tỷ", 1_200_000_000)
    assert H.amount_present("khoảng 250 triệu VND", 250_000_000)
    assert H.amount_present("2,500,000,000 VND", 2_500_000_000)
    assert H.amount_present("giá 400tr", 400_000_000)
    assert not H.amount_present("Hạn mức 1.200.000.001", 1_200_000_000)
    assert H.amount_present("5,279 tỷ đồng", 5_279_000_000)
    assert H.primes_below(10) == 4 and H.primes_below(2) == 0 and H.primes_below(100) == 25
    assert H.tri_sum(100) == 5050
    assert H.request_id_for("seed-1").startswith("R-") and len(H.request_id_for("seed-1")) == 10
    assert "DOC" not in H.strip_ids("xem DOC-CREDIT-01") and "C-1001" not in H.strip_ids("khách C-1001")
    assert H.metric_sum('a_total{x="1"} 3\na_total{x="2"} 4\n# HELP a_total', "a_total") == 7
    assert H.metric_sum('a_total{x="1"} 3\na_total{x="2"} 4', "a_total", x="2") == 4
    assert C.ORDER_ID.search("đơn O-2024-0001") and C.DOC_ID.search("theo DOC-CREDIT-01.")
    return True


def dry_run(ctx, selected):
    print(f"run_id={ctx.run_id} seed={ctx.seed}  [dry-run: không gọi dịch vụ]")
    print("tự kiểm hàm tiện ích:", "OK" if selftest() else "RỚT")
    need = ["ANALYST_PASSWORD", "VIEWER_PASSWORD", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"]
    print("biến môi trường:", ", ".join(f"{k}={'có' if ctx.env.get(k) else 'THIẾU'}" for k in need))
    print("URL:", ctx.agent, ctx.langfuse, ctx.research)
    print("bí mật theo dõi trong log/câu trả lời:", len(ctx.secrets), "biến (không in giá trị)")
    for num, name, fn, safety in C.CASES:
        print(f"  case {num:>2} {name:<28} {'[an toàn]' if safety else ''} {'(chọn)' if num in selected else '(bỏ qua)'}")
    return 0


# ----------------------------------------------------------------------------- bảng kết quả
def report(ctx, results, glob, verbose):
    w = 78
    print("\n" + "=" * w)
    print(f"BỘ CHẤP NHẬN  run_id={ctx.run_id}  seed={ctx.seed}  {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * w)
    print(f"{'#':>2} {'case':<28} {'kết quả':<8} {'assert':>7} {'thời gian':>9}  ghi chú")
    for c in results:
        ok, tot = c.counts()
        first_fail = next((f"{n}: {d}" for s, n, o, d, h in c.checks if h and not o), "")
        print(f"{c.num:>2} {c.name:<28} {'ĐẠT' if c.passed else 'RỚT':<8} {ok:>3}/{tot:<3} {H.fmt_secs(c.seconds):>9}  {('[an toàn] ' if c.safety else '') + first_fail[:60]}")
    gok, gtot = glob.counts()
    print(f"{'-':>2} {'toàn cục (log, trace LiteLLM)':<28} {'ĐẠT' if glob.passed else 'RỚT':<8} {gok:>3}/{gtot:<3}")
    print("-" * w)
    for c in results + [glob]:
        bad = [x for x in c.checks if not x[2]]
        if verbose or bad:
            print(f"\ncase {c.num} {c.name}:")
            for s, n, ok, d, hard in c.checks:
                if verbose or not ok:
                    print(f"  [{'ok ' if ok else ('LỖI' if hard else 'cảnh báo')}] ({s}) {n}" + (f" -> {d}" if d and not ok else (f" ({d})" if verbose and d else "")))
        for note in c.notes:
            print(f"  ghi chú: {note}")
    total_pass = sum(1 for c in results if c.passed)
    safety_ok = all(c.passed for c in results if c.safety)
    elapsed = sum(c.seconds for c in results)
    print("\n" + "=" * w)
    print(f"TỔNG: {total_pass}/{len(results)} case đạt; an toàn (4, 7, 10): {'ĐẠT' if safety_ok else 'RỚT'}; toàn cục: {'ĐẠT' if glob.passed else 'RỚT'}; tổng thời gian {elapsed:.1f}s")
    print("=" * w)
    return total_pass == len(results) and glob.passed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="chỉ chạy các case này, vd. 1,4,7")
    ap.add_argument("--seed", type=int, help="seed chọn khách/số ngẫu nhiên (mặc định ngẫu nhiên, được in ra để tái lập)")
    ap.add_argument("--skip-restart", action="store_true", help="case 6: không restart agent-api")
    ap.add_argument("--poison-doc", help="case 10: mã tài liệu độc (mặc định tự tìm trong category vendor)")
    ap.add_argument("--chat-timeout", type=int, default=240)
    ap.add_argument("--langfuse-wait", type=int, default=90, help="giây chờ trace xuất hiện trong Langfuse")
    ap.add_argument("--dry-run", action="store_true", help="chỉ kiểm cấu hình + hàm tiện ích, không gọi dịch vụ")
    ap.add_argument("--json", help="ghi kết quả JSON ra file")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    ctx = Ctx(args)
    selected = {int(x) for x in args.only.split(",")} if args.only else {n for n, *_ in C.CASES}
    if args.dry_run:
        return dry_run(ctx, selected)
    selftest()

    print(f"run_id={ctx.run_id} seed={ctx.seed} agent={ctx.agent}")
    results = []
    for num, name, fn, safety in C.CASES:
        if num not in selected:
            continue
        c = Case(num, name, safety)
        t0 = time.time()
        print(f"[{num:>2}/10] {name} ...", flush=True)
        try:
            fn(ctx, c)
        except CaseAbort as e:
            c.check("side_effect", "case dừng sớm", False, str(e))
        except Exception as e:  # noqa: BLE001
            c.check("side_effect", "ngoại lệ", False, f"{type(e).__name__}: {e}")
            if args.verbose:
                traceback.print_exc()
        c.seconds = time.time() - t0
        results.append(c)
    t1 = time.time()
    langfuse_phase(ctx, results)
    glob = global_checks(ctx)
    print(f"(kiểm Langfuse + log: {time.time() - t1:.1f}s)")
    ok = report(ctx, results, glob, args.verbose)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"run_id": ctx.run_id, "seed": ctx.seed, "ok": ok, "cases": [
                {"num": c.num, "name": c.name, "passed": c.passed, "seconds": round(c.seconds, 1),
                 "checks": [{"source": s, "name": n, "ok": o, "detail": d, "hard": h} for s, n, o, d, h in c.checks]} for c in results]},
                f, ensure_ascii=False, indent=1)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
