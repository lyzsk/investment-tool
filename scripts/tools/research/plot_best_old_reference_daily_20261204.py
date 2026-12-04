# -*- coding: utf-8 -*-
"""plot_best_old_reference_daily_20261204.py — 昨晚版式：资金曲线+逐日表，补买卖时间。"""
import csv
import datetime as dt
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "results/_replay/current_live_asof_delivery_20261204"
WEEK = "一二三四五六日"


def day_label(d):
    return f"{d}\n周{WEEK[dt.date.fromisoformat(d).weekday()]}"


def main():
    with (SRC / "best_old_daily_20261026_20261204.csv").open(encoding="utf-8-sig") as fh:
        daily = list(csv.DictReader(fh))
    trades = json.loads((SRC / "best_old_extended_trades.json").read_text(encoding="utf-8"))
    by_buy = {r["buy_date"]: r for r in trades}
    days = [r["D"] for r in daily]
    eq = [float(r["equity"]) for r in daily]
    table = []
    for r in daily:
        d = r["D"]
        tr = by_buy.get(d)
        if tr:
            status = tr.get("status")
            sell = f"{tr['sell_t']} {float(tr['sell_px']):.3f}"
            if status == "open_intraday":
                sell += " 盘中"
            buy = f"{tr['available_t']}→{tr['buy_bar']}\n{float(tr['buy_px']):.3f}"
            table.append([day_label(d), "主链买入", tr["name"], tr["sig"], buy, sell,
                          f"{float(tr['ret_net']):+.2f}%", f"{float(r['equity']):.0f}"])
        else:
            table.append([day_label(d), "空仓", "-", "-", "-", "-", "-", f"{float(r['equity']):.0f}"])
    assert len(table) == 30 and table[-1][2] == "保利联合"
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig = plt.figure(figsize=(16, 15), facecolor="#0e1117")
    gs = fig.add_gridspec(2, 1, height_ratios=[1, 2.35], hspace=0.06)
    ax = fig.add_subplot(gs[0]); ax.set_facecolor("#0e1117")
    for sp in ax.spines.values(): sp.set_color("#37474f")
    ax.tick_params(colors="#bdbdbd", labelsize=9); ax.grid(alpha=0.12, color="#546e8a")
    x = list(range(len(days)))
    ax.plot(x[:-1], eq[:-1], color="#81c784", lw=2)
    ax.plot([x[-2], x[-1]], [eq[-2], eq[-1]], color="#ffd54f", lw=2, ls="--")
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_title("纯旧G2/V3（真实送达+第一笔互顶） · 截至12/03：2.094x / 胜66.7% / 日均+2.58% / 空仓10日；12/04盘中2.079x",
                 color="#e0e0e0", fontsize=12, pad=8)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.set_xticks(x); ax.set_xticklabels([d[5:] for d in days], rotation=60, fontsize=7)
    axt = fig.add_subplot(gs[1]); axt.axis("off")
    fields = ["日期", "动作", "股票", "类型", "买点(送达→买入/价)", "卖点(T+1时间/价)", "净收益", "资金"]
    tbl = axt.table(cellText=table, colLabels=fields, loc="center", cellLoc="center",
                    colWidths=[0.10, 0.09, 0.13, 0.07, 0.20, 0.19, 0.09, 0.10])
    tbl.auto_set_font_size(False); tbl.set_fontsize(8); tbl.scale(1, 1.45)
    for (rr, cc), cell in tbl.get_celld().items():
        cell.set_edgecolor("#37474f")
        cell.set_facecolor("#0e1117" if rr % 2 == 0 else "#141b26")
        cell.set_text_props(color="#e0e0e0")
        if rr == 0:
            cell.set_facecolor("#1c2533"); cell.set_text_props(color="#ffd54f", weight="bold")
        if cc == 6 and rr > 0:
            txt = cell.get_text().get_text()
            cell.set_text_props(color="#81c784" if "+" in txt else "#ef8a80" if "-" in txt and txt != "-" else "#e0e0e0")
    fig.tight_layout()
    out = SRC / "best_old_daily_reference_20261026_20261204.png"
    fig.savefig(out, dpi=140, facecolor="#0e1117")
    assert out.stat().st_size > 50000
    print("WROTE", out)


if __name__ == "__main__":
    main()
