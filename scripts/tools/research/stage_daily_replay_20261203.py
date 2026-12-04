# -*- coding: utf-8 -*-
"""stage_daily_replay_20261203.py — 情绪阶段闸的逐日回放表 + 资金曲线。
买：09:41档第1张，全天顺延；情绪阶段=退潮/高潮 -> 不买（空仓日）；
卖：T+1 09:30~09:40:59（-6%止损/+8%回落2%，未触发截止）。
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import sentiment_stage as SS  # noqa: E402

R = X.R
OUT = ROOT / "results/live/stage_daily_replay_20261203"


def main():
    ds = R.days(X.START, X.END)
    events = []
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in ds:
            events.append(e)
    stages = {}
    for d in ds:
        st = SS.stage_of(SS.md_stats(SS.prev_md_day(d)))
        stages[d] = st
    R._EVENTS.update({d: [e for e in events if e["D"] == d] for d in ds})
    prev = set()
    for d in ds:
        cur = {x["code"] for x in R._EVENTS[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur
    X.FIXED_SELL_END = "09:40"
    res = X.sim(ds, 1, "09:41", 1, "15:00", predicate=lambda d, e: stages.get(d) not in ("退潮", "高潮"))
    st = X.stats(res, len(ds))
    print("stage_gate", json.dumps({k: v for k, v in st.items() if k != "skipped"}, ensure_ascii=False))

    by_buy = {r["buy_date"]: r for r in res["rows"]}
    daily = []
    last_eq = 100000.0
    for d in ds:
        stg = stages.get(d, "中性")
        r = by_buy.get(d)
        if r:
            eq = float(r["equity"])
            if r.get("status") == "closed":
                last_eq = eq
                daily.append([d, stg, "交易", r["name"], r["sig"], f"{r['buy_bar']} {r['buy_px']:.2f}",
                              f"{r['sell_date']} {r['sell_t']} {r['sell_px']:.2f}", f"{r['ret_net']:+.1f}%", f"{eq:.0f}", r["why"]])
            else:
                daily.append([d, stg, "持仓中", r["name"], r["sig"], f"{r['buy_bar']} {r['buy_px']:.2f}",
                              "待12/03卖", f"{r['ret_net']:+.1f}%", f"{eq:.0f}", r["why"]])
        else:
            daily.append([d, stg, "空仓", "-", "-", "-", "-", "-", f"{last_eq:.0f}",
                          "退潮/高潮不买" if stg in ("退潮", "高潮") else "无买入卡"])

    fields = ["日期", "阶段", "动作", "股票", "信号", "买点", "卖点", "净收益", "资金", "卖法"]
    with OUT.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh); w.writerow(fields); w.writerows(daily)

    # 图：上资金曲线，下逐日表
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig = plt.figure(figsize=(15, 14), facecolor="#0e1117")
    gs = fig.add_gridspec(2, 1, height_ratios=[1, 2.2], hspace=0.08)
    ax = fig.add_subplot(gs[0])
    ax.set_facecolor("#0e1117")
    for sp in ax.spines.values():
        sp.set_color("#37474f")
    ax.tick_params(colors="#bdbdbd", labelsize=8)
    ax.grid(alpha=0.12, color="#546e7a")
    eqs = []
    eq = 100000.0
    for row in daily:
        eq = float(row[8])
        eqs.append(eq)
    ax.plot(range(len(ds)), eqs, color="#66bb6a", lw=2)
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_title(f"情绪阶段闸 · 09:41固定档 · 逐日回放（10/26–12/02）：{st['mult']:.3f}x / 日均{st['daily_pct']:+.2f}% / n={st['n']} / 空仓{st['no_signal_days']}日",
                 color="#e0e0e0", fontsize=12, pad=8)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.set_xticks(range(len(ds)))
    ax.set_xticklabels([d[5:] for d in ds], rotation=60, fontsize=7)

    axt = fig.add_subplot(gs[1])
    axt.axis("off")
    cell = []
    for row in daily:
        cell.append(row)
    tbl = axt.table(cellText=cell, colLabels=fields, loc="center", cellLoc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8)
    tbl.scale(1, 1.45)
    for (r, c), cellobj in tbl.get_celld().items():
        cellobj.set_edgecolor("#37474f")
        cellobj.set_facecolor("#0e1117" if r % 2 == 0 else "#141b26")
        cellobj.set_text_props(color="#e0e0e0")
        if r == 0:
            cellobj.set_facecolor("#1c2533")
            cellobj.set_text_props(color="#ffd54f", weight="bold")
    fig.tight_layout()
    fig.savefig(OUT.with_suffix(".png"), dpi=120, facecolor="#0e1117")
    print("WROTE", OUT.with_suffix(".png"))
    print("WROTE", OUT.with_suffix(".csv"))


if __name__ == "__main__":
    main()
