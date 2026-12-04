# -*- coding: utf-8 -*-
"""12/03 修正口径：T+1 卖出截止 = 买入档开始前 1 分钟（先卖后买，资金到账才买）。
买：m分钟固定档第1张【买入】，不足/买不进全天顺延；m=1..5；首选档 09:31~09:55。
卖：T+1 [09:30, 首选档前1分钟] 内 -6%止损 / +8%武装后峰值回落2%；未触发才截止。
选优：全期复利（不按前/后段筛选）；n>=20；空仓日只报告、不剔除。
"""
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402

R = X.R
START, END = X.START, X.END
WIDTHS = (1, 2, 3, 4, 5)
FALLBACKS = {"全天": "15:00"}
BASE = ROOT / "results/live/signal_strategy_sellbeforebuy_20261203"


def prev_min(t):
    h, m = map(int, t.split(":"))
    m -= 1
    if m < 0:
        h -= 1
        m = 59
    return f"{h:02d}:{m:02d}"


def main():
    ds = R.days(START, END)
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

    t0 = time.time()
    results = []
    for width in WIDTHS:
        starts = [a for a, _ in X.session_buckets(width) if "09:31" <= a <= "09:55"]
        for preferred in starts:
            sell_end = prev_min(preferred)
            X.FIXED_SELL_END = sell_end
            for flabel, fallback in FALLBACKS.items():
                res = X.sim(ds, width, preferred, 1, fallback)
                st = X.stats(res, len(ds))
                results.append({"width": width, "preferred": preferred, "sell_end": sell_end,
                                "nth": 1, "fallback": flabel, **st, "result": res})
        print(f"width={width} done {time.time()-t0:.1f}s total={len(results)}", flush=True)

    # 全期选优：n>=20，按倍数；空仓日只报告
    cand = [x for x in results if x["n"] >= 20]
    best = max(cand, key=lambda x: (x["mult"], x["win"], -(x["worst"] or -999)))
    summary = [{k: v for k, v in x.items() if k != "result"} for x in results]
    BASE.with_suffix(".json").write_text(json.dumps({
        "rule": "T+1 sell 09:30~preferred-1min; buy m-min fixed slot first card; m=1..5; preferred 09:31~09:55; nth=1; fallback all day",
        "start": START, "end": END, "days": ds, "stop": X.STOP,
        "best": {k: v for k, v in best.items() if k != "result"}, "summary": summary},
        ensure_ascii=False, indent=1), encoding="utf-8")

    fields = ["width", "preferred", "sell_end", "nth", "fallback", "n", "open", "win", "avg", "med", "worst", "best",
              "mult", "closed_mult", "total_pct", "daily_pct", "closed_daily_pct", "no_signal_days"]
    with BASE.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(summary)

    tfields = ["buy_date", "sell_date", "code", "name", "sig", "new", "bucket_start", "bucket_end", "signal_t",
               "available_t", "buy_bar", "buy_px", "sell_t", "sell_px", "ret_net", "equity", "why", "source", "status"]
    best_csv = ROOT / "results/live/signal_strategy_best_sellbeforebuy_20261203.csv"
    with best_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=tfields, extrasaction="ignore"); w.writeheader(); w.writerows(best["result"]["rows"])

    print("\n=== 每个宽度最优（全期，n>=20，按倍数）===", flush=True)
    for wd in WIDTHS:
        sub = [x for x in cand if x["width"] == wd]
        if not sub:
            continue
        b = max(sub, key=lambda x: (x["mult"], x["win"]))
        print(f"m={wd} 首选{b['preferred']} 卖截止{b['sell_end']} n={b['n']} 胜{b['win']:.1f}% 均{b['avg']:+.2f}% "
              f"倍数{b['mult']:.3f} 日均{b['daily_pct']:+.2f}% 前{b['early']['avg']:+.2f}/后{b['late']['avg']:+.2f} "
              f"最差{b['worst']:+.2f}% 空仓{b['no_signal_days']}", flush=True)

    print("\n=== 全期 Top20（n>=20，按倍数）===", flush=True)
    cand.sort(key=lambda x: (x["mult"], x["win"]), reverse=True)
    for x in cand[:20]:
        print(f"m={x['width']} {x['preferred']} 卖{x['sell_end']} n={x['n']} 胜{x['win']:.1f}% 均{x['avg']:+.2f}% "
              f"倍数{x['mult']:.3f} 日均{x['daily_pct']:+.2f}% 前{x['early']['avg']:+.2f}/后{x['late']['avg']:+.2f} "
              f"最差{x['worst']:+.2f}% 空仓{x['no_signal_days']}", flush=True)

    print("\nBEST", json.dumps({k: v for k, v in best.items() if k != "result"}, ensure_ascii=False), flush=True)
    print("WROTE", BASE.with_suffix(".json"), flush=True)

    import render_strategy_result as RR
    RR.BASE = BASE.with_suffix(".json")
    RR.TRADES = best_csv
    RR.OUT = ROOT / "results/live/signal_strategy_best_sellbeforebuy_20261203.png"
    RR.main()


if __name__ == "__main__":
    main()
