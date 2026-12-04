# -*- coding: utf-8 -*-
"""selection_daily_replay_ext_20261203.py — 选股层（新规则直通+旧票需5导师）逐日回放，回放到 2026-12-03。

口径：1分钟档 09:41–09:42 第1张【买入】，无则全天顺延；T+1 卖 09:30–09:40:59
      （-6%止损 / +8%武装后峰值回落2% / 未触发截止）；全仓复利；先卖后买。
数据：10/26–12/02 复用 results/live/signal_strategy_events_20261203.jsonl（免重算 grade）；
      12/03 现建（旧信号=signals.jsonl 重算 card_state，新规则=3秒 book 首触发）。
另输出 12/03「今天实际（旧规则） vs 新规则重判」差异表。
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
OUT = ROOT / "results/live/selection_daily_replay_ext_20261203"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def load_saved_events():
    grouped = {}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        grouped.setdefault(e["D"], []).append(e)
    R._EVENTS.update(grouped)
    print("events reused", sum(len(v) for v in grouped.values()), "days", len(grouped), flush=True)


def main():
    X.END = END
    X.FIXED_SELL_END = "09:40"   # 卖到 09:40:59
    R.EVENT_END = "14:57:00"
    R.NEW_END = "14:56:59"
    R.ALL_DAY_NEW = True
    R.VISIBLE_LAG_S = 9
    ds = R.days(X.START, END)
    load_saved_events()
    R.prepare(ds, END)
    tags = {d: set().union(*[R.tags(d, x) for x in FIVE]) for d in ds}

    def gate(d, e):
        return e.get("new") == 1 or e["code"] in tags[d]

    res = X.sim(ds, 1, "09:41", 1, "15:00", predicate=gate)
    raw = X.sim(ds, 1, "09:41", 1, "15:00", predicate=None)
    for r in res["rows"]:
        if r.get("status") == "open":
            r["sell_date"] = "待12/04"
    st = X.stats(res, len(ds))
    st_raw = X.stats(raw, len(ds))
    print("GATED", json.dumps({k: st[k] for k in ("n", "open", "win", "avg", "mult", "daily_pct", "early", "late", "no_signal_days")}, ensure_ascii=False), flush=True)
    print("RAW  ", json.dumps({k: st_raw[k] for k in ("n", "open", "win", "avg", "mult", "daily_pct", "no_signal_days")}, ensure_ascii=False), flush=True)

    # ---------- 12/03 今日实际（card_log base_state=买入 首卡） vs 新规则重判 ----------
    actual = {}
    p = ROOT / "results/_live/2026-12-03/card_log.jsonl"
    for l in p.open(encoding="utf-8", errors="replace"):
        e = json.loads(l)
        g = e.get("grade")
        act = (g.get("action") if isinstance(g, dict) else None) or e.get("action")
        if act == "buy" and e.get("base_state") == "买入" and e["code"] not in actual:
            actual[e["code"]] = (e["t"], e["name"], e.get("sig"), float(e.get("px") or 0))
    ev03 = R.events(END, END)
    first = {}
    for e in sorted(ev03, key=lambda x: (x["available_t"], -x["new"])):
        first.setdefault(e["code"], e)
    rows_cmp = []
    for c, e in sorted(first.items(), key=lambda kv: kv[1]["available_t"]):
        g = gate(END, e)
        rows_cmp.append([e["available_t"][:8], c, e["name"], e["sig"], "新" if e["new"] else "旧",
                         "直通" if e["new"] else ("在名单" if c in tags[END] else "不在名单"),
                         "买入" if g else "观察", f"{e['px']:.2f}"])
    md = ["# 12/03 新规则重判 vs 今天实际（旧规则）", "",
          "> 新规则=新规则直通；旧信号需 5 位导师 T-1/T-2 名单。今天实际=card_log 第一张 base_state=买入。", "",
          "## 今天窗口（09:30–09:41）可成交候选（新规则视角）", "",
          "| 可见时间 | 代码 | 名称 | 信号 | 新旧 | 闸判定 | 结论 | 信号价 |", "|---|---|---|---|---|---|---|---|"]
    for r in rows_cmp:
        md.append("| " + " | ".join(r) + " |")
    md += ["", "## 今天实际（旧规则就能推【买入】）", "",
           "| 时间 | 代码 | 名称 | 信号 | 价格 |", "|---|---|---|---|---|"]
    for c, (t, n, sig, px) in sorted(actual.items(), key=lambda kv: kv[1][0]):
        md.append(f"| {t} | {c} | {n} | {sig} | {px:.2f} |")
    gap = [r for r in res["rows"] if r["buy_date"] == END]
    md += ["", "## 回放链 12/03 的买入（新规则）", ""]
    if gap:
        g0 = gap[0]
        md.append(f"- {g0['name']}（{g0['code']}）{g0['sig']} {'新' if g0['new'] else '旧'}："
                  f"信号 {g0['signal_t']} → 买 {g0['buy_bar']} {g0['buy_px']:.3f}，待 12/04 卖")
    raw03 = [r for r in raw["rows"] if r["buy_date"] == END]
    if raw03:
        r0 = raw03[0]
        md.append(f"- 对照·不加选股闸：{r0['name']}（{r0['code']}）{r0['sig']}，买 {r0['buy_bar']} {r0['buy_px']:.3f}")
    md.append("")
    cmp_p = ROOT / "results/live/selection_today_vs_new_20261203.md"
    cmp_p.write_text("\n".join(md), encoding="utf-8")

    # ---------- 逐日表 ----------
    stages = {d: SS.stage_of(SS.md_stats(SS.prev_md_day(d))) for d in ds}
    by_buy = {r["buy_date"]: r for r in res["rows"]}
    daily, last_eq = [], 100000.0
    for d in ds:
        r = by_buy.get(d)
        if r:
            eq = float(r["equity"])
            if r.get("status") == "closed":
                last_eq = eq
                daily.append([d, stages.get(d, "-"), "交易", f"{r['name']}", r["sig"],
                              f"{r['buy_bar']} {r['buy_px']:.2f}",
                              f"{r['sell_date']} {r['sell_t']} {r['sell_px']:.2f}",
                              f"{r['ret_net']:+.1f}%", f"{eq:.0f}", r["why"]])
            else:
                daily.append([d, stages.get(d, "-"), "持仓中", f"{r['name']}", r["sig"],
                              f"{r['buy_bar']} {r['buy_px']:.2f}", "待12/04卖",
                              f"{r['ret_net']:+.1f}%", f"{eq:.0f}", r["why"]])
        else:
            daily.append([d, stages.get(d, "-"), "空仓", "-", "-", "-", "-", "-", f"{last_eq:.0f}",
                          "无买入卡"])
    fields = ["日期", "阶段", "动作", "股票", "信号", "买点", "卖点", "净收益", "资金", "卖法"]
    with OUT.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(fields)
        w.writerows(daily)
    OUT.with_suffix(".json").write_text(json.dumps(
        {"end": END, "stats": {k: st[k] for k in ("n", "open", "win", "avg", "mult", "daily_pct",
                                                  "early", "late", "no_signal_days", "worst")},
         "rows": res["rows"]}, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------- 图 ----------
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
    ax.plot(range(len(ds)), [float(x[8]) for x in daily], color="#ffd54f", lw=2)
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_title(f"选股层（新规则直通+旧票需导师）· 09:41档 / 09:40:59卖 · 回放到 {END}："
                 f"{st['mult']:.3f}x / 日均{st['daily_pct']:+.2f}% / 空仓{st['no_signal_days']} / 12/03持仓待12/04卖",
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
    print("WROTE", cmp_p, flush=True)
    print("\n".join(md[:40]), flush=True)


if __name__ == "__main__":
    main()
