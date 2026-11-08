# -*- coding: utf-8 -*-
"""exit_calib.py — 按振幅分档校准止盈/止损(11/8 建, 零 token)

用户 11/8: 固定 2% 对 20cm 卖飞, 固定 -1% 水下接飞刀。要按波动率动态。
本脚本用 T+1 分钟路径, 对每个振幅档试多组 (止盈, 止损), 看哪组"止盈先到"比例最高。
振幅 = 本票近 30 个交易日 (high-low)/prev 的中位(%)。
输出 results/_live/exit_calib.json
"""
import argparse
import collections
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import t1_exit as T  # noqa: E402

TP = (1.5, 2.0, 2.5, 3.0, 4.0)
SL = (0.8, 1.0, 1.5, 2.0)
SIGS = ("S2", "D1", "S11", "S4a", "S4p", "S1", "S3", "S10", "S4c", "S12")
BINS = ((0, 3, "<3%"), (3, 5, "3~5%"), (5, 8, "5~8%"), (8, 99, ">8%"))


def amp30(code, D):
    ks = T.load_daily(code)
    rows = [x for x in ks.values() if x.get("d", "") < D][-31:]
    vals = []
    for a, b in zip(rows, rows[1:]):
        try:
            vals.append((float(b["h"]) - float(b["l"])) / float(a["c"]) * 100)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
    return st.median(vals) if vals else None


def bin_of(a):
    if a is None:
        return "未知"
    for lo, hi, name in BINS:
        if lo <= a < hi:
            return name
    return "未知"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-10-19")
    ap.add_argument("--to", dest="end", default="2026-11-06")
    a = ap.parse_args()
    days = T.trade_days()
    nd = {d: days[i + 1] for i, d in enumerate(days[:-1])}
    stat = collections.defaultdict(lambda: collections.defaultdict(lambda: {"n": 0, "tp_first": 0, "sl_first": 0, "both": 0, "none": 0}))
    for D in days:
        if not (a.start <= D <= a.end):
            continue
        f = T.LIVE / D / "signals.jsonl"
        if not f.exists():
            continue
        evs = []
        for line in f.open(encoding="utf-8"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("sig") not in SIGS or str(e.get("code", ""))[:2] in ("11", "12"):
                continue
            evs.append(e)
        if not evs:
            continue
        nday = nd.get(D)
        if not nday:
            continue
        mins = T.load_minutes(nday, {str(e["code"]) for e in evs})
        for e in evs:
            code, px = str(e["code"]), float(e.get("px") or 0)
            bars = [b for b in mins.get(code, []) if b[0] >= "09:30:00"]
            if not bars or not px:
                continue
            amp = amp30(code, D)
            lim = int(e.get("lim") or 10)   # 11/8: lim×振幅 交叉分组
            b = f"{lim}cm|{bin_of(amp)}"
            for tp in TP:
                itp = T._first_hit(bars, px * (1 + tp / 100))
                for sl in SL:
                    isl = T._first_low(bars, px * (1 - sl / 100))
                    z = stat[b][(tp, sl)]
                    z["n"] += 1
                    if itp is None and isl is None:
                        z["none"] += 1
                    elif itp is None:
                        z["sl_first"] += 1
                    elif isl is None:
                        z["tp_first"] += 1
                    elif itp < isl:
                        z["tp_first"] += 1
                    elif isl < itp:
                        z["sl_first"] += 1
                    else:
                        z["both"] += 1
    out = {}
    for b, rows in stat.items():
        out[b] = {}
        for (tp, sl), z in rows.items():
            n = z["n"]
            out[b][f"tp{tp}/sl{sl}"] = {"n": n, "tp_first": round(z["tp_first"] / n, 3) if n else None,
                                        "sl_first": round(z["sl_first"] / n, 3) if n else None,
                                        "none": round(z["none"] / n, 3) if n else None}
    p = ROOT / "results" / "_live" / "exit_calib.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[written] {p}")
    for b, rows in out.items():
        best = sorted(((k, v["tp_first"]) for k, v in rows.items() if v["tp_first"] is not None),
                      key=lambda x: -x[1])[:5]
        print(b, "n=", next(iter(rows.values()))["n"], "top:", best)


if __name__ == "__main__":
    main()
