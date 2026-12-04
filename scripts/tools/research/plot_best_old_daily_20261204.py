# -*- coding: utf-8 -*-
"""plot_best_old_daily_20261204.py — 最佳纯旧主链：10/26至今逐日买卖与资金图。"""
import csv
import datetime as dt
import json
import sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import current_live_asof_20261204 as M  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import signal_strategy_search as X  # noqa: E402
import oversold_fill as O  # noqa: E402

SRC = ROOT / "results/_replay/current_live_asof_delivery_20261204"
FEE = 0.001
TODAY = "2026-12-04"


def close(d, code):
    return float((R.dr(d).get(R.sym(code)) or {})["close"])


def main():
    days = R.days("2026-10-26", "2026-12-03")
    with (SRC / "old_only_trades.csv").open(encoding="utf-8-sig") as fh:
        trades = list(csv.DictReader(fh))
    decisions = json.loads((SRC / "old_only_decisions.json").read_text(encoding="utf-8"))
    by_buy = {r["buy_date"]: r for r in trades}
    by_sell = {r["sell_date"]: r for r in trades if r["status"] == "closed"}
    cash, pos, curve, daily = 100000.0, None, [], []
    for d, dec in zip(days, decisions):
        sold = None
        if pos:
            sold = by_sell[d]
            cash = float(sold["equity"]); pos = None
        bought = None
        if dec["chosen"]:
            bought = by_buy[d]
            qty, buy = int(bought["qty"]), float(bought["buy_px"])
            cash -= qty * buy * (1 + FEE)
            equity = cash + qty * close(d, bought["code"])
            pos = bought
        else:
            equity = cash
        curve.append(equity)
        daily.append({"D": d, "buy": dec["chosen"], "sold": sold, "equity": equity})
    assert pos and pos["code"] == "601869" and abs(curve[-1] / 100000 - 2.0943) < 0.001
    # 今天先卖长飞光纤。
    R.EVENT_START, R.EVENT_END, R.NEW_END = "09:30:00", "14:57:00", "14:56:59"
    R.ALL_DAY_NEW, R.VISIBLE_LAG_S = True, 9
    M.DELIVERY_MODE = "actual"
    # 本地缺长飞光纤分钟线，使用已落盘的腾讯单票分钟收盘补OHLC近似（仅09:30~09:40卖出）。
    if not (O.load_minute(TODAY).get(pos["code"]) or {}):
        doc = json.loads((SRC / "tencent_601869_20261204_minute.json").read_text(encoding="utf-8"))
        raw = doc["data"]["sh601869"]["data"]["data"]
        bars, prev = {}, None
        for line in raw:
            p = line.split(); hm = p[0][:2] + ":" + p[0][2:]; cl = float(p[1])
            op = prev if prev is not None else cl
            bars[hm] = {"open": op, "high": max(op, cl), "low": min(op, cl), "close": cl}
            prev = cl
        R.mn(TODAY)[R.sym(pos["code"])] = bars
    else:
        M.ensure_code_minutes(TODAY, pos["code"])
    sp = X.sell_plan(TODAY, {"code": pos["code"], "buy_px": float(pos["buy_px"]), "sell_end": "09:40"})
    qty_old = int(pos["qty"]); buy_old = float(pos["buy_px"])
    cash += qty_old * sp["sell_px"] * (1 - FEE)
    ret_old = (sp["sell_px"] * (1 - FEE) / (buy_old * (1 + FEE)) - 1) * 100
    sold_today = {**pos, "sell_date": TODAY, **sp, "ret_net": ret_old, "equity": cash, "status": "closed"}
    # 今天只买第一张可执行纯旧主链卡。
    # 今日日线尚未生成；next_fill只需分钟成交，涨停价缺失按0处理，不猜日线字段。
    R._DR[TODAY] = {}
    data = M.DayData([TODAY], need_dip=False)
    candidates, _, _ = data.candidates(TODAY, include_new=False, dip_mode="none")
    chosen, fill, event = None, None, None
    for e in candidates:
        if not e.get("odds_ok"):
            continue
        M.ensure_code_minutes(TODAY, e["code"])
        f, why = R.next_fill(TODAY, e)
        if not f or f["buy_bar"] + ":59" < sp["available"]:
            continue
        chosen = {"time": e["available_t"], "kind": "old", "sig": e["sig"], "code": e["code"],
                  "name": e["name"], "buy_bar": f["buy_bar"], "buy_px": f["buy_px"]}
        fill, event = f, e
        break
    assert chosen and chosen["code"] == "002037", chosen
    qty = int(cash / (fill["buy_px"] * 100)) * 100
    cash -= qty * fill["buy_px"] * (1 + FEE)
    bars = O.load_minute(TODAY).get(chosen["code"]) or {}
    hm = max(bars)
    now_px = float(bars[hm]["close"])
    equity = cash + qty * now_px
    curve.append(equity)
    open_today = {"buy_date": TODAY, "sell_date": "盘中", "code": chosen["code"], "name": chosen["name"],
                  "sig": chosen["sig"], "signal_t": event["t"], "available_t": event["available_t"],
                  "buy_bar": fill["buy_bar"], "buy_px": fill["buy_px"], "qty": qty,
                  "sell_t": hm, "sell_px": now_px, "ret_net": (now_px / fill["buy_px"] / (1 + FEE) - 1) * 100,
                  "equity": equity, "status": "open_intraday", "why": "盘中估值"}
    daily.append({"D": TODAY, "buy": chosen, "sold": sold_today, "equity": equity})
    all_days = days + [TODAY]
    rets = [(v / (100000 if i == 0 else curve[i - 1]) - 1) * 100 for i, v in enumerate(curve)]
    # 数据表。
    out_csv = SRC / "best_old_daily_20261026_20261204.csv"
    with out_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        fields = ["D", "buy_name", "buy_code", "sig", "arrival", "buy_bar", "buy_px", "sell_name", "sell_t", "sell_px", "closed_ret", "equity", "daily_ret"]
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader()
        for i, row in enumerate(daily):
            b, s = row["buy"], row["sold"]
            w.writerow({"D": row["D"], "buy_name": b["name"] if b else "空仓", "buy_code": b["code"] if b else "",
                        "sig": b["sig"] if b else "", "arrival": b["time"] if b else "", "buy_bar": b["buy_bar"] if b else "",
                        "buy_px": b["buy_px"] if b else "", "sell_name": s["name"] if s else "", "sell_t": s["sell_t"] if s else "",
                        "sell_px": s["sell_px"] if s else "", "closed_ret": s["ret_net"] if s else "",
                        "equity": row["equity"], "daily_ret": rets[i]})
    # 资金图。
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]; plt.rcParams["axes.unicode_minus"] = False
    fig, (ax, bx) = plt.subplots(2, 1, figsize=(17, 10), sharex=True, gridspec_kw={"height_ratios": [1.5, 1]})
    fig.patch.set_facecolor("#0b0b0b")
    for a in (ax, bx):
        a.set_facecolor("#191919")
        for spx in a.spines.values(): spx.set_color("#474747"); spx.set_linewidth(0.7)
        a.tick_params(colors="#9c9c9c"); a.grid(axis="y", color="#303030", lw=0.7); a.set_axisbelow(True)
    x = list(range(len(all_days))); y = [v / 100000 for v in curve]
    ax.plot(x[:-1], y[:-1], color="#338ced", lw=2.2, label="历史收盘估值")
    ax.plot([x[-2], x[-1]], [y[-2], y[-1]], color="#e76624", lw=2.2, ls="--", label="12/04盘中估值")
    ax.scatter([x[-2]], [y[-2]], s=48, color="#338ced", edgecolor="#191919", lw=2)
    ax.scatter([x[-1]], [y[-1]], s=52, color="#e76624", edgecolor="#191919", lw=2)
    ax.annotate(f"12/03 {y[-2]:.3f}x", (x[-2], y[-2]), xytext=(-70, 14), textcoords="offset points", color="#efefef", fontsize=11)
    ax.annotate(f"盘中 {y[-1]:.3f}x", (x[-1], y[-1]), xytext=(8, 0), textcoords="offset points", color="#efefef", fontsize=11, fontweight="bold")
    ax.axhline(1, color="#474747", lw=0.8); ax.set_xlim(-0.5, len(all_days) + 2)
    ax.set_ylabel("资金倍数（10万起）", color="#9c9c9c")
    ax.set_title("最佳候选：纯旧G2/V3 · 无新规则直通、无超跌D", color="#efefef", fontsize=17, loc="left", pad=14)
    ax.text(0, 1.01, "真实送达顺序 · 第一笔可执行成交 · 后续互顶 · T+1卖出 · 买卖各0.1%", transform=ax.transAxes, color="#9c9c9c")
    leg = ax.legend(loc="upper left", frameon=True); leg.get_frame().set_facecolor("#191919"); leg.get_frame().set_edgecolor("#474747")
    for t in leg.get_texts(): t.set_color("#efefef")
    colors = ["#0aac23" if r > 0 else "#dc3c3d" if r < 0 else "#474747" for r in rets]
    colors[-1] = "#e76624"
    bx.bar(x, rets, color=colors, width=0.68); bx.axhline(0, color="#474747", lw=0.8)
    bx.set_ylabel("每日收益（%）", color="#9c9c9c"); bx.set_xticks(x)
    bx.set_xticklabels([d[5:] for d in all_days], rotation=60, ha="right", color="#9c9c9c")
    fig.subplots_adjust(left=0.065, right=0.95, top=0.9, bottom=0.14)
    png1 = SRC / "best_old_daily_equity_20261026_20261204.png"
    fig.savefig(png1, dpi=150, facecolor=fig.get_facecolor()); plt.close(fig)
    # 每日买卖明细图。
    fig, ax = plt.subplots(figsize=(20, 17)); fig.patch.set_facecolor("#0b0b0b"); ax.axis("off")
    headers = ["日期", "买入股票/信号", "送达→买入", "买入价", "卖出股票", "卖出时间/价", "单笔收益", "当日资金"]
    cells = []
    for row in daily:
        b, s = row["buy"], row["sold"]
        cells.append([row["D"], f"{b['name']}({b['code']}) {b['sig']}" if b else "空仓",
                      f"{b['time']}→{b['buy_bar']}" if b else "—", f"{b['buy_px']:.3f}" if b else "—",
                      f"{s['name']}({s['code']})" if s else "—", f"{s['sell_t']} / {float(s['sell_px']):.3f}" if s else "—",
                      f"{float(s['ret_net']):+.2f}%" if s else "—", f"{row['equity']/100000:.3f}x"])
    tb = ax.table(cellText=cells, colLabels=headers, cellLoc="center", colLoc="center", loc="center",
                  colWidths=[0.09, 0.19, 0.13, 0.08, 0.18, 0.15, 0.08, 0.08])
    tb.auto_set_font_size(False); tb.set_fontsize(10); tb.scale(1, 1.45)
    for (r, c), cell in tb.get_celld().items():
        cell.set_edgecolor("#303030"); cell.set_linewidth(0.6)
        cell.set_facecolor("#252525" if r % 2 else "#191919")
        cell.get_text().set_color("#efefef")
        if r == 0: cell.set_facecolor("#303030"); cell.get_text().set_fontweight("bold")
        if c == 6 and r > 0:
            txt = cell.get_text().get_text()
            cell.get_text().set_color("#53c556" if "+" in txt else "#eb6263" if "-" in txt else "#efefef")
    ax.set_title("每日买卖个股明细 · 纯旧G2/V3最佳候选（12/04为盘中）", color="#efefef", fontsize=18, pad=20)
    png2 = SRC / "best_old_daily_trades_20261026_20261204.png"
    fig.savefig(png2, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor()); plt.close(fig)
    extended = [r for r in trades if r["status"] == "closed"] + [sold_today, open_today]
    (SRC / "best_old_extended_trades.json").write_text(json.dumps(extended, ensure_ascii=False, indent=1), encoding="utf-8")
    assert png1.stat().st_size > 50000 and png2.stat().st_size > 50000
    print(json.dumps({"through_1203": curve[-2] / 100000, "intraday_1204": equity / 100000,
                      "today_sold": {"name": sold_today["name"], "ret": ret_old},
                      "today_buy": chosen, "mark_time": hm, "mark_px": now_px,
                      "equity_png": str(png1), "trades_png": str(png2), "csv": str(out_csv)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
