# -*- coding: utf-8 -*-
"""消融：固定09:41卖出窗口下，买入首选档是否仍为09:41最优。
复用 signal_strategy_events_20261203.jsonl 缓存，零token；FIXED_SELL_END=09:41。
范围：1分钟档 nth=1 全天顺延 全首选档 + 5分钟09:40/09:50对照（旧口径practical第2~4名）。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402

R = X.R
X.FIXED_SELL_END = "09:41"
OUT = ROOT / "results/live/signal_fixed_0941_grid_20261203"


def main():
    ds = R.days(X.START, X.END)
    grouped = {d: [] for d in ds}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in grouped:
            grouped[e["D"]].append(e)
    R._EVENTS.update(grouped)
    combos = [(1, a, 1) for a, _ in X.session_buckets(1) if "09:30" <= a <= "09:55"]
    combos += [(5, "09:40", 1), (5, "09:40", 2), (5, "09:50", 2)]
    prev = set()
    for d in ds:
        cur = {x["code"] for x in R._EVENTS[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur
    results = []
    for width, preferred, nth in combos:
        res = X.sim(ds, width, preferred, nth, "15:00")
        st = X.stats(res, len(ds))
        results.append({"width": width, "preferred": preferred, "nth": nth, **st})
        print(f"done w={width} {preferred} nth={nth} mult={st['mult']:.3f}", flush=True)
    results.sort(key=lambda x: (x["width"], x["preferred"], x["nth"]))
    OUT.with_suffix(".json").write_text(json.dumps({
        "rule": "FIXED_SELL_END=09:41; vary buy preferred slot; nth/fallback per combo",
        "start": X.START, "end": X.END, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("WROTE", OUT.with_suffix(".json"), flush=True)
    print("\n=== 1min nth=1 全天 (fixed sell 09:41) ===", flush=True)
    for x in results:
        if x["width"] != 1:
            continue
        ea, la = x["early"], x["late"]
        fmt = lambda v: "-" if v is None else f"{v:+.2f}"
        print(f"{x['preferred']} n={x['n']:>2} win={fmt(x['win'])} avg={fmt(x['avg'])} mult={x['mult']:.3f} "
              f"early={ea['n']}/{fmt(ea['avg'])} late={la['n']}/{fmt(la['avg'])} idle={x['no_signal_days']} worst={fmt(x['worst'])}", flush=True)
    print("\n=== practical: n>=20, both segments >0, idle==0 ===", flush=True)
    pr = [x for x in results if x["n"] >= 20 and x["no_signal_days"] == 0
          and (x["early"]["avg"] or -9) > 0 and (x["late"]["avg"] or -9) > 0
          and x["early"]["n"] >= 3 and x["late"]["n"] >= 3]
    for x in sorted(pr, key=lambda x: -x["mult"]):
        print(f"w={x['width']} {x['preferred']} nth={x['nth']} mult={x['mult']:.3f} "
              f"early={x['early']['avg']:+.2f} late={x['late']['avg']:+.2f} n={x['n']}", flush=True)


if __name__ == "__main__":
    main()
