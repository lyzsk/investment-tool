# -*- coding: utf-8 -*-
"""selection_daily_replay_v2_20261203.py — 真实可达规则链（到 2026-12-03）：

  信号 = 实盘链路自己产出的旧信号（检测层代码未变；12/03 已用真代码重放验证：
         新规则 N6/N7/N8/L1/Z1/Q1/T91 29 天实盘 0 条 = 不可达，剔除）；
  卡闸 = 新规则直通（无事件）∪ 旧信号需 5 位导师名单（明日部署版）；
  买卖 = 09:41档第1张 / 顺延全天 / T+1 09:30–09:40:59(-6%/+8%回落2%) / 全仓复利。
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import sentiment_stage as SS  # noqa: E402

END = "2026-12-03"
OUT = ROOT / "results/live/selection_daily_replay_v2_20261203"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def main():
    X.END = END
    X.FIXED_SELL_END = "09:40"
    R.ALL_DAY_NEW = True
    R.NEW_END = "14:56:59"
    ds = R.days(X.START, END)
    grouped = {}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        grouped.setdefault(e["D"], []).append(e)
    R._EVENTS.update(grouped)
    R.prepare(ds, END)
    tags = {d: set().union(*[R.tags(d, x) for x in FIVE]) for d in ds}

    def gate(d, e):   # 只放行实盘可达的旧信号且落在导师名单
        return e.get("new") == 0 and e["code"] in tags[d]

    res = X.sim(ds, 1, "09:41", 1, "15:00", predicate=gate)
    st = X.stats(res, len(ds))
    print("V2", json.dumps({k: st[k] for k in ("n", "open", "win", "avg", "mult", "daily_pct",
                                               "early", "late", "no_signal_days", "worst")}, ensure_ascii=False), flush=True)

    stages = {d: SS.stage_of(SS.md_stats(SS.prev_md_day(d))) for d in ds}
    by_buy = {r["buy_date"]: r for r in res["rows"]}
    daily, last_eq = [], 100000.0
    for d in ds:
        r = by_buy.get(d)
        if r:
            eq = float(r["equity"])
            closed = r.get("status") == "closed"
            if closed:
                last_eq = eq
            daily.append([d, stages.get(d, "-"), "交易" if closed else "持仓中", r["name"], r["sig"],
                          f"{r['buy_bar']} {r['buy_px']:.2f}",
                          f"{r['sell_date']} {r['sell_t']} {r['sell_px']:.2f}" if closed else "待卖",
                          f"{r['ret_net']:+.1f}%", f"{eq:.0f}", r["why"] if closed else "持仓中"])
        else:
            daily.append([d, stages.get(d, "-"), "空仓", "-", "-", "-", "-", "-",
                          f"{last_eq:.0f}", "无过闸买入卡"])
    fields = ["日期", "阶段", "动作", "股票", "信号", "买点", "卖点", "净收益", "资金", "卖法"]
    with OUT.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(fields)
        w.writerows(daily)
    OUT.with_suffix(".json").write_text(json.dumps({"stats": {k: st[k] for k in ("n", "open", "mult", "daily_pct", "no_signal_days")},
                                                   "rows": res["rows"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig = plt.figure(figsize=(15, 15), facecolor="#0e1117")
    gs = fig.add_gridspec(2, 1, height_ratios=[1, 2.4], hspace=0.06)
    ax = fig.add_subplot(gs[0])
    ax.set_facecolor("#0e1117")
    for sp in ax.spines.values():
        sp.set_color("#37474f")
    ax.tick_params(colors="#bdbdbd", labelsize=9)
    ax.grid(alpha=0.12, color="#546e7a")
    ax.plot(range(len(ds)), [float(x[8]) for x in daily], color="#4fc3f7", lw=2)
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_title(f"真实可达链（旧信号+5导师闸；新规则不可达剔除）· 09:41档 / 09:40:59卖 · 到 {END}："
                 f"{st['mult']:.3f}x / 日均{st['daily_pct']:+.2f}% / 空仓{st['no_signal_days']}日",
                 color="#e0e0e0", fontsize=12, pad=8)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.set_xticks(range(len(ds)))
    ax.set_xticklabels([d[5:] for d in ds], rotation=60, fontsize=7)
    axt = fig.add_subplot(gs[1])
    axt.axis("off")
    tbl = axt.table(cellText=daily, colLabels=fields, loc="center", cellLoc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8)
    tbl.scale(1, 1.45)
    for (rr, cc), cellobj in tbl.get_celld().items():
        cellobj.set_edgecolor("#37474f")
        cellobj.set_facecolor("#0e1117" if rr % 2 == 0 else "#141b26")
        cellobj.set_text_props(color="#e0e0e0")
        if rr == 0:
            cellobj.set_facecolor("#1c2533")
            cellobj.set_text_props(color="#ffd54f", weight="bold")
    fig.tight_layout()
    fig.savefig(OUT.with_suffix(".png"), dpi=120, facecolor="#0e1117")
    print("WROTE", OUT.with_suffix(".png"), flush=True)
    print("\n".join(" | ".join(map(str, r)) for r in daily[-4:]), flush=True)


if __name__ == "__main__":
    main()
