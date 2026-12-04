# -*- coding: utf-8 -*-
"""12/03 新口径全网格：T+1 必须在 09:30~09:40:59 清仓（赶 09:41 后第一张买入卡）。
买：m分钟固定档第1张【买入】，不足/买不进全天顺延；m=1..5；首选档 09:30~09:55。
卖：T+1 [09:30,09:40:59] 内 -6%止损 / +8%武装后峰值回落2%；未触发 09:40:59 截止。
"""
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402

X.FIXED_SELL_END = "09:40"
R = X.R
START, END = X.START, X.END
WIDTHS = (1, 2, 3, 4, 5)
FALLBACKS = {"早盘至09:55": "09:55", "至10:30": "10:30", "全天": "15:00"}
BASE = ROOT / "results/live/signal_strategy_search_sell0940_20261203"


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
        starts = [a for a, _ in X.session_buckets(width) if "09:30" <= a <= "09:55"]
        for preferred in starts:
            for flabel, fallback in FALLBACKS.items():
                res = X.sim(ds, width, preferred, 1, fallback)
                st = X.stats(res, len(ds))
                results.append({"width": width, "preferred": preferred, "nth": 1,
                                "fallback": flabel, **st, "result": res})
        print(f"width={width} done {time.time()-t0:.1f}s total={len(results)}", flush=True)

    def practical(x):
        return (x["n"] >= 20 and x["no_signal_days"] == 0
                and (x["early"]["avg"] or -9) > 0 and (x["late"]["avg"] or -9) > 0
                and x["early"]["n"] >= 3 and x["late"]["n"] >= 3)

    pr = [x for x in results if practical(x)]
    best = max(pr, key=lambda x: (x["mult"], x["win"], -(x["worst"] or -999))) if pr else max(
        [x for x in results if x["n"] >= 20], key=lambda x: x["mult"])
    summary = [{k: v for k, v in x.items() if k != "result"} for x in results]
    BASE.with_suffix(".json").write_text(json.dumps({
        "rule": "T+1 sell 09:30~09:40:59; buy m-min fixed slot first card; m=1..5; preferred 09:30~09:55; nth=1",
        "start": START, "end": END, "days": ds, "stop": X.STOP,
        "best": {k: v for k, v in best.items() if k != "result"}, "summary": summary},
        ensure_ascii=False, indent=1), encoding="utf-8")

    # 全量 CSV
    fields = ["width", "preferred", "nth", "fallback", "n", "open", "win", "avg", "med", "worst", "best",
              "mult", "closed_mult", "total_pct", "daily_pct", "closed_daily_pct", "no_signal_days"]
    with BASE.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(summary)

    # 最佳逐笔
    tfields = ["buy_date", "sell_date", "code", "name", "sig", "new", "bucket_start", "bucket_end", "signal_t",
               "available_t", "buy_bar", "buy_px", "sell_t", "sell_px", "ret_net", "equity", "why", "source", "status"]
    best_csv = ROOT / "results/live/signal_strategy_best_sell0940_20261203.csv"
    with best_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=tfields, extrasaction="ignore"); w.writeheader(); w.writerows(best["result"]["rows"])

    # 矩阵 CSV（nth=1 全天）
    mrows = [x for x in summary if x["nth"] == 1 and x["fallback"] == "全天"]
    with (ROOT / "results/live/signal_strategy_matrix_sell0940_20261203.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields + ["early_n", "early_avg", "late_n", "late_avg"], extrasaction="ignore")
        w.writeheader()
        for x in mrows:
            w.writerow({**x, "early_n": x["early"]["n"], "early_avg": x["early"]["avg"],
                        "late_n": x["late"]["n"], "late_avg": x["late"]["avg"]})

    # 矩阵：每个宽度最好的首选档（nth=1 全天）
    print("\n=== 每个宽度最好的首选档（nth=1，全天，按倍数） ===", flush=True)
    per_w = {}
    for x in mrows:
        if x["n"] < 20:
            continue
        cur = per_w.get(x["width"])
        if cur is None or x["mult"] > cur["mult"]:
            per_w[x["width"]] = x
    for wd in sorted(per_w):
        x = per_w[wd]
        print(f"m={wd} 首选{x['preferred']} n={x['n']} 胜{x['win']:.1f}% 均{x['avg']:+.2f}% "
              f"倍数{x['mult']:.3f} 日均{x['daily_pct']:+.2f}% 前{x['early']['avg']:+.2f}/后{x['late']['avg']:+.2f} "
              f"最差{x['worst']:+.2f}% 空仓{x['no_signal_days']}", flush=True)

    # 最佳宽度的首选档曲线
    print(f"\n=== 最佳组合：{best['width']}分钟 {best['preferred']} 第1张 {best['fallback']} ===", flush=True)
    for x in mrows:
        if x["width"] == best["width"] and x["fallback"] == best["fallback"]:
            print(f"首选{x['preferred']} n={x['n']} 胜{x['win']:.1f}% 均{x['avg']:+.2f}% 倍数{x['mult']:.3f} "
                  f"日均{x['daily_pct']:+.2f}% 前{x['early']['avg']:+.2f}/后{x['late']['avg']:+.2f} 最差{x['worst']:+.2f}%", flush=True)

    print("\n=== 达标组合 Top15（n>=20，两段正，0空仓，按倍数） ===", flush=True)
    pr.sort(key=lambda x: (x["mult"], x["win"]), reverse=True)
    for x in pr[:15]:
        print(f"m={x['width']} {x['preferred']} {x['fallback']} n={x['n']} 胜{x['win']:.1f}% 均{x['avg']:+.2f}% "
              f"倍数{x['mult']:.3f} 日均{x['daily_pct']:+.2f}% 前{x['early']['avg']:+.2f}/后{x['late']['avg']:+.2f} "
              f"最差{x['worst']:+.2f}% 空仓{x['no_signal_days']}", flush=True)

    print("\nBEST", json.dumps({k: v for k, v in best.items() if k != "result"}, ensure_ascii=False), flush=True)
    print("WROTE", BASE.with_suffix(".json"), flush=True)

    # 渲染最佳图
    import render_strategy_result as RR
    RR.BASE = BASE.with_suffix(".json")
    RR.TRADES = best_csv
    RR.OUT = ROOT / "results/live/signal_strategy_best_sell0940_20261203.png"
    RR.main()


if __name__ == "__main__":
    main()
