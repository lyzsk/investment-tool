# -*- coding: utf-8 -*-
"""mentor_emptyday_20261203.py — 空仓日导师真人腿分析（零 token）。

V3 空仓日（12 天）里，5 位导师（刘忆青/芷影/量化小号/做手德融/星见野）的买入腿：
  - 腿实际收益 ret（导师自己的结果）；
  - 统一口径：买价 bp → T+1 09:30–09:40:59（-6%/+8%回落2%/截止，X.sell_plan）。
按特征分组找正期望组合：prev_board、pct_open、gap、amount、bt 时段、lhb。
"""
import csv
import json
import statistics as ST
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402

EMPTY = ["2026-10-26", "2026-10-28", "2026-10-29", "2026-11-03", "2026-11-06", "2026-11-12",
         "2026-11-13", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-25", "2026-11-27"]
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def legs():
    out = []
    with (ROOT / "results/live/mentor_leg_full2_20261202.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["ledger"] in FIVE and r["is_cb"] == "False":
                out.append(r)
    return out


def main():
    X.END = "2026-12-03"
    X.FIXED_SELL_END = "09:40"
    days = RP.day_dirs("2026-09-01", "2026-12-03")
    all_legs = legs()
    emp = [r for r in all_legs if r["d"] in EMPTY]
    oth = [r for r in all_legs if r["d"] not in EMPTY and r["d"] >= "2026-10-26"]

    def stat(rows, key="ret"):
        vals = [float(r[key]) for r in rows if r.get(key) not in (None, "", "None")]
        if not vals:
            return "n=0"
        return f"n={len(vals)} 胜{sum(v > 0 for v in vals) / len(vals) * 100:.1f}% 均{ST.fmean(vals):+.2f}% 中位{ST.median(vals):+.2f}%"

    print("空仓日腿(ret):", stat(emp), flush=True)
    print("非空仓日腿(ret):", stat(oth), flush=True)
    print("空仓日按导师:", {l: stat([r for r in emp if r["ledger"] == l]) for l in FIVE}, flush=True)

    # 统一 T+1 口径（只算空仓日腿）
    t1rows = []
    for r in emp:
        d = r["d"]
        if d not in days:
            continue
        ni = days.index(d) + 1
        if ni >= len(days):
            continue
        nxt = days[ni]
        try:
            bp = float(r["bp"])
        except (TypeError, ValueError):
            continue
        if bp <= 0:
            continue
        sp = X.sell_plan(nxt, {"code": r["code"], "buy_px": bp, "sell_end": "09:40"})
        if not sp or not sp.get("sell_px"):
            continue
        t1 = (sp["sell_px"] * (1 - R.FEE) / (bp * (1 + R.FEE)) - 1) * 100
        r["t1"] = t1
        t1rows.append(r)
    print("空仓日腿 统一T+1:", stat(t1rows, "t1"), flush=True)

    groups = defaultdict(list)
    for r in t1rows:
        pb = r["prev_board"]
        groups[f"prev_board={pb}"].append(r)
        try:
            po = float(r["pct_open"])
        except (TypeError, ValueError):
            po = 0.0
        ob = "低开<-2" if po < -2 else ("-2~0" if po < 0 else ("0~2" if po < 2 else ">2"))
        groups[f"开盘{ob}"].append(r)
        bt = r["bt"] or ""
        slot = "竞价" if bt <= "09:30" else ("早盘<10" if bt < "10:00" else ("上午" if bt < "11:30" else "午后"))
        groups[f"时段{slot}"].append(r)
        groups[f"sig昨涨停" if pb != "0" else "sig无板"].append(r)
    for k in sorted(groups):
        print(f"  {k}: ret {stat(groups[k])} | T1 {stat(groups[k], 't1')}", flush=True)
    # 明细
    print("== 空仓日腿明细:", flush=True)
    for r in sorted(t1rows, key=lambda x: x["d"]):
        print(f"  {r['d']} {r['ledger']} {r['code']} bt{r['bt']} bp{r['bp']} 板{r['prev_board']} "
              f"开{r['pct_open']} ret{float(r['ret']):+.1f}% T1{r['t1']:+.1f}%", flush=True)


if __name__ == "__main__":
    main()
