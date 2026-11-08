# -*- coding: utf-8 -*-
"""cushion_check_20261108.py — 零 token 验证：信号时档位/板序 → T+1 收益

数据：results/_live/*/signals.jsonl（10 天 14400 条）+ downloads/quotes/daily（1678 票）
口径：A 股 T+1；买入价 = 信号 px；T+1 可卖价 = 次日 open/high/close
分桶：sig × 板序（D-1 连续涨停数）× 13 档
用途：验证"二板该买还是该卖"取决于档位/回踩，而不是板序本身。
"""
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
DAILY = ROOT / "downloads" / "quotes" / "daily"
LIVE = ROOT / "results" / "_live"

BIN13 = [(9.5, 99, "涨停"), (8, 9.5, ">8"), (6, 8, "6~8"), (4, 6, "4~6"),
         (2, 4, "2~4"), (0.2, 2, "0~2"), (-0.2, 0.2, "平"), (-2, -0.2, "−2~0"),
         (-4, -2, "−4~−2"), (-6, -4, "−6~−4"), (-8, -6, "−8~−6"),
         (-9.5, -8, "<−8"), (-99, -9.5, "跌停")]


def bin13(p):
    for lo, hi, n in BIN13:
        if lo <= p < hi:
            return n
    return "?"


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


def board_before(b, D):
    """D 之前连续涨停天数（收盘/前收 >= 9.5%）"""
    days = sorted(k for k in b if k < D)
    n = 0
    for i in range(len(days) - 1, 0, -1):
        try:
            c1 = float(b[days[i]]["c"])
            c0 = float(b[days[i - 1]]["c"])
        except (KeyError, TypeError, ValueError):
            break
        if c1 / c0 - 1 >= 0.095:
            n += 1
        else:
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
        "open": round(median(r["r1o"] for r in rs), 2),
        "high": round(median(r["r1h"] for r in rs), 2),
        "close": round(median(r["r1c"] for r in rs), 2),
        "win_high": round(sum(1 for r in rs if r["r1h"] > 0) / len(rs) * 100, 1),
        "win_close": round(sum(1 for r in rs if r["r1c"] > 0) / len(rs) * 100, 1),
    }


def main():
    rows, miss_daily, no_next = [], 0, 0
    for f in sorted(LIVE.glob("*/signals.jsonl")):
        D = f.parent.name   # 日线 d 格式 2026-11-05，不要去掉横线
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            code, px, pct, sig = e.get("code"), e.get("px"), e.get("pct"), e.get("sig")
            if not code or not px or pct is None:
                continue
            b = bars(code)
            if not b:
                miss_daily += 1
                continue
            d1 = next_day(b, D)
            if not d1:
                no_next += 1
                continue
            try:
                px = float(px)
                d0 = b.get(D) or {}
                prev_days = sorted(k for k in b if k < D)
                prev_close = float(b[prev_days[-1]]["c"]) if prev_days else None
                day_chg = (float(d0["c"]) / prev_close - 1) * 100 if d0.get("c") and prev_close else None
                day_zt = bool(day_chg is not None and day_chg >= 9.5)
                rows.append({
                    "D": D, "sig": sig, "code": code, "px": px,
                    "bin": bin13(float(pct)), "pct": float(pct),
                    "board_prev": board_before(b, D),
                    "day_zt": day_zt,
                    "r1o": (float(d1["o"]) / px - 1) * 100,
                    "r1h": (float(d1["h"]) / px - 1) * 100,
                    "r1c": (float(d1["c"]) / px - 1) * 100,
                })
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue

    print(f"总样本 {len(rows)} · 日线缺失 {miss_daily} · 无次日 {no_next}")

    # 按 sig × 前一日板序 × 当天是否封板
    g = defaultdict(list)
    for r in rows:
        g[(r["sig"], r["board_prev"], r["day_zt"])].append(r)
    print("\n== sig × 前一日板序 × 当天封板（n>=20）")
    for k in sorted(g, key=lambda x: (str(x[0]), x[1], x[2])):
        if len(g[k]) >= 20:
            print(k, agg(g[k]))

    # 重点：当日二板（前一日板序=1）
    print("\n== 当日二板（board_prev=1）× 13档 × 当天封板")
    for zt in (True, False):
        print(f" day_zt={zt}")
        for b13 in [x[2] for x in BIN13]:
            rs = [r for r in rows if r["board_prev"] == 1 and r["bin"] == b13 and r["day_zt"] == zt]
            if len(rs) >= 5:
                print("  ", b13, agg(rs))

    # 重点信号 × 当日二板
    for sig in ("S1", "S7", "S11", "S4a", "S4b"):
        print(f"\n== {sig} × 当日二板（board_prev=1）")
        for zt in (True, False):
            rs = [r for r in rows if r["sig"] == sig and r["board_prev"] == 1 and r["day_zt"] == zt]
            if len(rs) >= 3:
                print("  day_zt", zt, agg(rs))


if __name__ == "__main__":
    main()
