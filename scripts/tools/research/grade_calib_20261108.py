# -*- coding: utf-8 -*-
"""grade_calib_20261108.py — 逐信号诊断：档位/板序对 T+1 收益的区分度（零 token）

不调用 signal_context.build（太慢，每条重算世界快照）。
直接从 signals.jsonl + 日线算：
  - 信号时档位 water_level(pct, lim)
  - 前一日板序（连续涨停数）
  - T+1 可成交口径：开盘 / 全天最高 / 收盘（相对信号价）
然后按 sig × 档位、sig × 板序 分桶，输出 n / 中位 / 胜率。
判据：组间收盘中位差越大，该维度越该进 SPEC 权重。

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/grade_calib_20261108.py
"""
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
DAILY = ROOT / "downloads" / "quotes" / "daily"
LIVE = ROOT / "results" / "_live"
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
from signal_context import water_level  # noqa: E402

_CACHE = {}


def bars(code):
    if code in _CACHE:
        return _CACHE[code]
    f = DAILY / f"{code}.json"
    if not f.exists():
        _CACHE[code] = None
        return None
    try:
        j = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _CACHE[code] = None
        return None
    b = {x["d"]: x for x in j.get("klines", []) if x.get("d") and x.get("c")}
    _CACHE[code] = b
    return b


def limit_pct(code):
    c = str(code)
    if c.startswith(("300", "301", "688", "689")):
        return 20
    if c.startswith(("8", "4", "92")):
        return 30
    return 10


def prev_close(b, D):
    days = sorted(k for k in b if k < D)
    return float(b[days[-1]]["c"]) if days else None


def board_before(b, D):
    days = sorted(k for k in b if k < D)
    n = 0
    for i in range(len(days) - 1, 0, -1):
        try:
            if float(b[days[i]]["c"]) / float(b[days[i - 1]]["c"]) - 1 >= 0.095:
                n += 1
            else:
                break
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            break
    return n


def next_day(b, D):
    days = sorted(k for k in b if k > D)
    return b[days[0]] if days else None


def agg(rs):
    if not rs:
        return None
    return {
        "n": len(rs),
        "o": round(median(r["ro"] for r in rs), 2),
        "h": round(median(r["rh"] for r in rs), 2),
        "c": round(median(r["rc"] for r in rs), 2),
        "wc": round(sum(1 for r in rs if r["rc"] > 0) / len(rs) * 100, 1),
    }


def main():
    rows, skipped = [], defaultdict(int)
    for f in sorted(LIVE.glob("*/signals.jsonl")):
        D = f.parent.name
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            code, px, pct = e.get("code"), e.get("px"), e.get("pct")
            if not code or not px or pct is None:
                continue
            b = bars(code)
            if not b or D not in b:
                skipped["no_daily"] += 1
                continue
            d1 = next_day(b, D)
            if not d1:
                skipped["no_next"] += 1
                continue
            pv = prev_close(b, D)
            if not pv:
                skipped["no_prev"] += 1
                continue
            try:
                rows.append({
                    "D": D, "sig": e.get("sig"), "code": code, "px": float(px),
                    "wl": water_level(float(pct), limit_pct(code)),
                    "board": board_before(b, D),
                    "day_zt": (float(b[D]["c"]) / pv - 1) * 100 >= 9.5,
                    "ro": (float(d1["o"]) / float(px) - 1) * 100,
                    "rh": (float(d1["h"]) / float(px) - 1) * 100,
                    "rc": (float(d1["c"]) / float(px) - 1) * 100,
                })
            except (KeyError, TypeError, ValueError):
                skipped["bad"] += 1

    print(f"样本 {len(rows)} · 跳过 {dict(skipped)}")
    print("口径：T+1 可成交（开盘 / 全天最高 / 收盘），相对信号价；收胜=收盘>买价比例")

    g = defaultdict(list)
    for r in rows:
        g[(r["sig"], r["wl"])].append(r)
    gb = defaultdict(list)
    for r in rows:
        gb[(r["sig"], r["board"])].append(r)

    sigs = sorted({r["sig"] for r in rows}, key=str)
    for sig in sigs:
        print(f"\n===== {sig} =====")
        print(" 档位  n    开盘    最高    收盘   收胜%")
        for wl in range(12, -13, -1):
            z = agg(g.get((sig, wl)) or [])
            if z and z["n"] >= 5:
                print(f" {wl:+3d} {z['n']:4d} {z['o']:+7.2f} {z['h']:+7.2f} {z['c']:+7.2f} {z['wc']:6.1f}")
        print(" 前日板序  n    开盘    最高    收盘   收胜%")
        for bd in range(0, 6):
            z = agg(gb.get((sig, bd)) or [])
            if z and z["n"] >= 5:
                print(f" {bd:3d} {z['n']:4d} {z['o']:+7.2f} {z['h']:+7.2f} {z['c']:+7.2f} {z['wc']:6.1f}")

    # 区分度排名：档位极差、板序极差
    print("\n===== 区分度（收盘中位极差）=====")
    print("信号  档位极差(n>=5)  板序极差(n>=5)")
    for sig in sigs:
        ws = [agg(g[(sig, wl)]) for wl in range(-12, 13) if agg(g.get((sig, wl)))]
        ws = [x for x in ws if x and x["n"] >= 5]
        bs = [agg(gb[(sig, bd)]) for bd in range(0, 6) if agg(gb.get((sig, bd)))]
        bs = [x for x in bs if x and x["n"] >= 5]
        wr = round(max(x["c"] for x in ws) - min(x["c"] for x in ws), 2) if len(ws) >= 2 else None
        br = round(max(x["c"] for x in bs) - min(x["c"] for x in bs), 2) if len(bs) >= 2 else None
        print(f"{sig:5s} {str(wr):>12s} {str(br):>12s}")


if __name__ == "__main__":
    main()
