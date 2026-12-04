# -*- coding: utf-8 -*-
"""mentor_follow_firstboard_20261203.py — 导师首板"跟随"回测（零 token）。

与"全市场首板"不同：只在导师（5位）实际买入过的首板票里跟随。
口径：导师 d 日买 prev_board=1 的票（投资账本晚上才可见）→ d+1 日 09:41–10:00
      涨幅[-5%,+3%] 第一根分钟 open 跟随买（全仓）→ d+2 日 09:30–09:40:59 卖。
样本：10/26–12/01（分钟数据覆盖期），按日+票去重。
"""
import csv
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402

FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def main():
    X.END = "2026-12-03"
    X.FIXED_SELL_END = "09:40"
    legs = {}
    with (ROOT / "results/live/mentor_leg_full2_20261202.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["ledger"] in FIVE and r["is_cb"] == "False" and r["prev_board"] == "1" and r["d"] >= "2026-10-26":
                legs.setdefault((r["d"], r["code"]), r)
    print("导师首板腿(去重) n=", len(legs), flush=True)
    days = RP.day_dirs("2026-09-01", "2026-12-03")
    rows = []
    for (d, c), r in sorted(legs.items()):
        if d not in days:
            continue
        i = days.index(d)
        if i + 2 >= len(days):
            continue
        d1, d2 = days[i + 1], days[i + 2]
        kd = RP.load_day(d1)
        mn = RP.load_minute(d1)
        pc = float((kd.get(c) or {}).get("preClose") or 0)
        if pc <= 0:
            continue
        bars = mn.get(c) or {}
        ent = None
        for hm in sorted(bars):
            if not ("09:41" <= hm <= "10:00"):
                continue
            pct = (float(bars[hm]["close"]) / pc - 1) * 100
            if -5.0 <= pct <= 3.0:
                ent = (hm, float(bars[hm]["open"]))
                break
        if not ent:
            continue
        sp = X.sell_plan(d2, {"code": c, "buy_px": ent[1], "sell_end": "09:40"})
        if not sp or not sp.get("sell_px"):
            continue
        ret = (sp["sell_px"] * (1 - R.FEE) / (ent[1] * (1 + R.FEE)) - 1) * 100
        rows.append({"d": d, "follow": d1, "sell": d2, "code": c, "ledger": r["ledger"],
                     "buy": ent[1], "ret": ret, "why": sp["why"], "mentor_ret": float(r["ret"])})
    for x in rows:
        print(f"  {x['d']}买→{x['follow']}跟 {x['code']} {x['ledger']} buy{x['buy']:.2f} "
              f"T1{x['ret']:+.1f}% ({x['why']}) 导师同期{x['mentor_ret']:+.1f}%", flush=True)
    if rows:
        rr = [x["ret"] for x in rows]
        print(f"导师首板跟随 n={len(rr)} 胜{sum(v > 0 for v in rr) / len(rr) * 100:.1f}% "
              f"均{ST.fmean(rr):+.2f}% 中位{ST.median(rr):+.2f}% 合计{sum(rr):+.1f}%", flush=True)


if __name__ == "__main__":
    main()
