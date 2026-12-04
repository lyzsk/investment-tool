# -*- coding: utf-8 -*-
"""market_state_backtest_20261203.py — 实时市况状态 as-of 全档回测。

市况状态来自 market_state.py（指数相对均价/MA5/5分钟斜率；宽度可选）。
弱市（level=weak）时，该信号不买（card state 降为不买入/观察）；中性/强市照常。
买：1-5分钟固定档第1张，全天顺延；卖：T+1 卖到买档前1分钟（-6%止损/+8%回落2%）。
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import market_state_gate as MS  # noqa: E402

R = X.R
OUT = ROOT / "results/live/market_state_backtest_20261203"


def main():
    ds = R.days(X.START, X.END)
    events = []
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in ds:
            events.append(e)
    # 市况状态（as-of：每个事件用其 t 之前的指数序列）
    panel = {d: MS.series_from_panel(ROOT / "downloads/market" / d / "panel_minute.jsonl") for d in ds}
    st = {}
    weak_days = {}
    for e in events:
        d, t = e["D"], e["t"]
        s = MS.state(panel[d], t)
        st[(d, e["code"], t, e["sig"])] = s
        weak_days.setdefault(d, [0, 0])
        weak_days[d][1] += 1
        weak_days[d][0] += (s["level"] == "weak")
    print("states", len(st), "weak", sum(1 for s in st.values() if s["level"] == "weak"), flush=True)
    print("weak by day", {d: weak_days[d] for d in ds[:5]}, "...", {d: weak_days[d] for d in ds[-3:]}, flush=True)

    # 回测事件与分钟数据
    R._EVENTS.update({d: [e for e in events if e["D"] == d] for d in ds})
    prev = set()
    for d in ds:
        cur = {x["code"] for x in R._EVENTS[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur

    def state_pred(d, e):
        return st.get((d, e["code"], e["t"], e["sig"]), {}).get("level") != "weak"

    results = []
    for width in (1, 2, 3, 4, 5):
        for pref, _ in X.session_buckets(width):
            if not ("09:31" <= pref <= "09:55"):
                continue
            sell_end = f"{int(pref[:2]):02d}:{int(pref[3:5]) - 1:02d}" if int(pref[3:5]) > 0 else f"{int(pref[:2]) - 1:02d}:59"
            X.FIXED_SELL_END = sell_end
            for label, pred in (("base", None), ("state", state_pred)):
                res = X.sim(ds, width, pref, 1, "15:00", predicate=pred)
                results.append({"width": width, "preferred": pref, "sell_end": sell_end,
                                "kind": label, **X.stats(res, len(ds))})
    OUT.with_suffix(".json").write_text(json.dumps({"results": results,
        "weak_days": {d: weak_days[d] for d in ds}}, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n=== 09:41 base vs state ===")
    for x in results:
        if x["width"] == 1 and x["preferred"] == "09:41":
            print(x["kind"], "n", x["n"], "win %.1f" % x["win"], "avg %+.2f" % x["avg"],
                  "mult %.3f" % x["mult"], "daily %+.2f" % x["daily_pct"],
                  "early %+.2f/late %+.2f" % (x["early"]["avg"], x["late"]["avg"]),
                  "worst %+.2f" % x["worst"], "idle", x["no_signal_days"])
    sres = [x for x in results if x["kind"] == "state" and x["n"] >= 20]
    b = max(sres, key=lambda x: (x["mult"], x["win"])) if sres else None
    print("\nBEST_STATE", json.dumps(b, ensure_ascii=False) if b else None)
    print("\n=== 每个宽度最佳 state ===")
    for wd in (1, 2, 3, 4, 5):
        sub = [x for x in sres if x["width"] == wd]
        if sub:
            x = max(sub, key=lambda x: x["mult"])
            print(f"m={wd} {x['preferred']} 卖{x['sell_end']} n={x['n']} 胜{x['win']:.1f}% 均{x['avg']:+.2f}% "
                  f"倍{x['mult']:.3f} 日均{x['daily_pct']:+.2f}% 前{x['early']['avg']:+.2f}/后{x['late']['avg']:+.2f} 最差{x['worst']:+.2f}% 空仓{x['no_signal_days']}")

    # 图：1分钟档 base vs state
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(13, 6), facecolor="#0e1117")
    ax.set_facecolor("#0e1117")
    for sp in ax.spines.values():
        sp.set_color("#37474f")
    ax.tick_params(colors="#bdbdbd")
    ax.grid(alpha=0.12, color="#546e7a")
    for kind, col, lab in (("base", "#546e7a", "无市况闸"), ("state", "#ffd54f", "实时市况闸")):
        sub = sorted([x for x in results if x["kind"] == kind and x["width"] == 1], key=lambda x: x["preferred"])
        ax.plot([x["preferred"] for x in sub], [x["mult"] for x in sub], color=col, lw=2, label=lab)
    ax.axhline(1.0, color="#ef5350", ls="--", lw=0.8)
    ax.set_title("1分钟固定档：无市况闸 vs 实时市况闸（弱市不买；T+1卖到档前1分钟）", color="#e0e0e0", fontsize=12)
    ax.set_ylabel("期末倍数", color="#bdbdbd")
    ax.legend(facecolor="#0e1117", edgecolor="#37474f", labelcolor="#e0e0e0")
    fig.tight_layout()
    png = ROOT / "results/live/market_state_slots_20261203.png"
    fig.savefig(png, dpi=130, facecolor="#0e1117")
    print("WROTE", png)
    print("WROTE", OUT.with_suffix(".json"))


if __name__ == "__main__":
    main()
