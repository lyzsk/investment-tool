# -*- coding: utf-8 -*-
"""selection_v3_daily_20261203.py — V3（G2 + 早盘阴量≤50%）逐日 as-of 回放图（零 token）。

口径：09:41 档第 1 张过闸买入卡，无则全天顺延；T+1 09:30–09:40:59（-6%/+8%回落2%/截止）；全仓复利。
输出 CSV + PNG（资金曲线 + 逐日表），供微信发送。
"""
import csv
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import sentiment_stage as SS  # noqa: E402

END = "2026-12-03"
OUT = ROOT / "results/live/selection_v3_daily_20261203"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def bear_old(d, e):
    bars = R.mn(d).get(R.sym(e["code"])) or {}
    up = dn = 0.0
    for hm, b in bars.items():
        if hm > e["t"][:5]:
            continue
        o, cl = float(b["open"]), float(b["close"])
        amt = float(b.get("amount") or 0)
        if cl >= o:
            up += amt
        else:
            dn += amt
    return dn / (up + dn) if (up + dn) > 0 else 0.0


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
    theme = {}
    for d in ds:
        p = ROOT / "results/_live" / d / "card_log.jsonl"
        if p.exists():
            for l in p.open(encoding="utf-8", errors="replace"):
                try:
                    e = json.loads(l)
                except ValueError:
                    continue
                theme[(d, str(e.get("code")), str(e.get("t")))] = e.get("theme_n") or 0

    cash, pos, rows, empty = 100000.0, None, [], 0
    daily = []
    stages = {d: SS.stage_of(SS.md_stats(SS.prev_md_day(d))) for d in ds}
    for D in ds:
        if pos:
            sp = X.sell_plan(D, {"code": pos["code"], "buy_px": pos["buy"], "sell_end": "09:40"})
            ret = (sp["sell_px"] * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
            cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
            rows.append({**pos, "ret": ret, "sell_date": D, "sell_px": sp["sell_px"], "why": sp["why"]})
            pos = None
        ev = X.bucketed(D, 1)
        pick = None
        for a, b in X.session_buckets(1):
            if a < "09:41" or a >= "15:00":
                continue
            xs = [e for e in ev[a] if e["new"] == 0
                  and (e["code"] in tags[D] or (theme.get((D, e["code"], e["t"])) or 0) >= 3)
                  and bear_old(D, e) <= 0.50]
            for e in xs:
                f, why = R.next_fill(D, e)
                if f:
                    pick = {"code": e["code"], "buy": f["buy_px"], "name": e["name"], "sig": e["sig"],
                            "bar": f["buy_bar"], "bear": bear_old(D, e)}
                    break
            if pick:
                break
        if pick:
            qty = int(cash / (pick["buy"] * 100)) * 100
            if qty >= 100:
                cash -= qty * pick["buy"] * (1 + R.FEE)
                pos = {"code": pick["code"], "buy": pick["buy"], "qty": qty, "D": D,
                       "name": pick["name"], "sig": pick["sig"], "bar": pick["bar"], "bear": pick["bear"]}
                daily.append({"D": D, "stage": stages.get(D, "-"), "act": "买入", "name": pick["name"],
                              "sig": pick["sig"], "buy": f"{pick['bar']} {pick['buy']:.2f}",
                              "sell": "", "ret": None, "eq": None, "bear": pick["bear"]})
        if pos is None:
            if not any(x["D"] == D for x in daily):
                daily.append({"D": D, "stage": stages.get(D, "-"), "act": "空仓", "name": "-", "sig": "-",
                              "buy": "-", "sell": "-", "ret": None, "eq": cash, "bear": None})
    if pos:
        close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
        if close > 0:
            cash += pos["qty"] * close
    # 卖出信息填回买入行
    sells = {}
    for r in rows:
        sells[r["D"]] = r
    table = []
    for d0 in daily:
        r = sells.get(d0["D"])
        if r:
            d0["ret"] = r["ret"]
            d0["eq"] = None
            d0["sell"] = f"{r['sell_date']} {r['why']} {r['sell_px']:.2f}"
        table.append(d0)
    # 资金曲线：按日结算（卖出日记资金，买入日记上一资金，持仓最后一天按收盘）
    eq_by_day = {}
    run_cash = 100000.0
    for D in ds:
        r = sells.get(D)
        if r:
            run_cash = None  # 由下方逐行现金流程统一算
    # 简化：重新按 rows 推每日权益
    eq = 100000.0
    curve = []
    open_pos = None
    for D in ds:
        r = sells.get(D)
        if r:
            eq = eq * (1 + r["ret"] / 100)
        curve.append((D, eq))
    mult = cash / 100000
    rets = [r["ret"] for r in rows]
    st = {"mult": round(mult, 3), "n": len(rets),
          "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1),
          "avg": round(ST.fmean(rets), 2), "daily": round((mult ** (1 / len(ds)) - 1) * 100, 2),
          "worst": round(min(rets), 1), "empty": sum(1 for d0 in table if d0["act"] == "空仓")}
    print(json.dumps(st, ensure_ascii=False), flush=True)
    fields = ["日期", "阶段", "动作", "股票", "信号", "买点", "卖点", "净收益", "资金", "阴量"]
    csv_rows = []
    eq_map = dict(curve)
    for d0 in table:
        csv_rows.append([d0["D"], d0["stage"], d0["act"], d0["name"], d0["sig"], d0["buy"], d0["sell"] or "-",
                         (f"{d0['ret']:+.1f}%" if d0["ret"] is not None else "-"),
                         f"{eq_map.get(d0['D'], 0):.0f}",
                         (f"{d0['bear']:.0%}" if d0["bear"] is not None else "-")])
    with OUT.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(fields)
        w.writerows(csv_rows)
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
    ax.plot(range(len(ds)), [v for _, v in curve], color="#ffd54f", lw=2)
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_title(f"V3 = G2 + 早盘阴量≤50% · 09:41档 / 09:40:59卖 · as-of 到 {END}："
                 f"{st['mult']:.3f}x / 胜{st['win']}% / 日均{st['daily']:+.2f}% / 空仓{st['empty']}日 / 最差{st['worst']}%",
                 color="#e0e0e0", fontsize=12, pad=8)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.set_xticks(range(len(ds)))
    ax.set_xticklabels([d[5:] for d in ds], rotation=60, fontsize=7)
    axt = fig.add_subplot(gs[1])
    axt.axis("off")
    tbl = axt.table(cellText=csv_rows, colLabels=fields, loc="center", cellLoc="center")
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
    print("WROTE", OUT.with_suffix(".csv"), flush=True)


if __name__ == "__main__":
    main()
