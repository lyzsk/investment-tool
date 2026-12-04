# -*- coding: utf-8 -*-
"""固定档 09:36：T+1 必须在 09:30~09:35:59 卖完（档前卖），档后买第一个【买入】信号。
买：1分钟09:36档第1张，没有则全天顺延；卖：-6%止损 / +8%武装回落2%，未触发 09:35:59 截止。
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402

R = X.R
X.FIXED_SELL_END = "09:35"
OUT = ROOT / "results/live/signal_fixed_0936_sell0935_20261203"


def main():
    ds = R.days(X.START, X.END)
    grouped = {d: [] for d in ds}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in grouped:
            grouped[e["D"]].append(e)
    R._EVENTS.update(grouped)
    prev = set()
    for d in ds:
        cur = {x["code"] for x in R._EVENTS[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur
    res = X.sim(ds, 1, "09:36", 1, "15:00")
    best = {"width": 1, "preferred": "09:36", "nth": 1, "fallback": "全天",
            "fixed_sell_end": "09:35", **X.stats(res, len(ds)), "result": res}
    OUT.with_suffix(".json").write_text(json.dumps({"rule": "1m 09:36 first; fallback all day; T+1 sell 09:30~09:35:59",
        "start": X.START, "end": X.END, "days": ds, "best": {k: v for k, v in best.items() if k != "result"}}, ensure_ascii=False, indent=1), encoding="utf-8")
    fields = ["buy_date", "sell_date", "code", "name", "sig", "new", "bucket_start", "bucket_end", "signal_t",
              "available_t", "buy_bar", "buy_px", "sell_t", "sell_px", "ret_net", "equity", "why", "source", "status", "fallback"]
    with OUT.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(res["rows"])
    md = ["# 固定09:36买入 / 09:35:59前卖出 · 10/26–12/02", "",
          "> 1分钟09:36档第1张【买入】，没有则全天顺延；T+1必须在09:30–09:35:59卖出，赶09:36档买入。", "",
          f"n={best['n']} 未卖={best['open']} 胜率={best['win']:.2f}% 均={best['avg']:+.2f}% 总收益={best['total_pct']:+.2f}% 日均={best['daily_pct']:+.2f}% 剔除未卖={best['closed_mult']:.3f}x 空仓日={best['no_signal_days']}",
          f"前段 n{best['early']['n']} 均{best['early']['avg']:+.2f}%；后段 n{best['late']['n']} 均{best['late']['avg']:+.2f}%。", "",
          "| 买入日 | 卖出日 | 股票 | 信号 | 实际买入档 | 买分钟 | 买价 | 卖时 | 卖价 | 净收益% | 资金 | 卖法 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["rows"]:
        md.append(f"| {r['buy_date']} | {r['sell_date']} | {r['name']}({r['code']}) | {r['sig']} | {r['bucket_start']}~{r['bucket_end']} | {r['buy_bar']} | {r['buy_px']:.3f} | {r['sell_t']} | {r['sell_px']:.3f} | {r['ret_net']:+.2f}% | {r['equity']:.0f} | {r['why']} |")
    OUT.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")
    import render_strategy_result as RR
    RR.BASE = OUT.with_suffix(".json")
    RR.TRADES = OUT.with_suffix(".csv")
    RR.OUT = OUT.with_suffix(".png")
    RR.main()
    print("FIXED0936_SELL0935", json.dumps({k: v for k, v in best.items() if k != "result"}, ensure_ascii=False))
    print("WROTE", OUT.with_suffix(".png"))


if __name__ == "__main__":
    main()
