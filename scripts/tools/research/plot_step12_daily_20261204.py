# -*- coding: utf-8 -*-
"""plot_step12_daily_20261204.py — 10:02 第一/二步回测逐日资金与收益图。"""
import csv
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_granularity_replay as R  # noqa: E402

OUT = ROOT / "results/_replay/current_live_asof_20261204"
DAYS = [d for d in R.days("2026-10-26", "2026-12-03")]
FEE = 0.001


def close(d, code):
    return float((R.dr(d).get(R.sym(code)) or {})["close"])


def load_variant(name):
    with (OUT / f"{name}_trades.csv").open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    decisions = json.loads((OUT / f"{name}_decisions.json").read_text(encoding="utf-8"))
    by_buy = {r["buy_date"]: r for r in rows}
    by_sell = {r["sell_date"]: r for r in rows if r["status"] == "closed"}
    cash, pos, curve = 100000.0, None, []
    for d, dec in zip(DAYS, decisions):
        assert d == dec["D"]
        if pos:
            assert pos["sell_date"] == d and d in by_sell, (name, d, pos)
            cash = float(by_sell[d]["equity"])
            pos = None
        if dec["chosen"]:
            r = by_buy[d]
            assert r["code"] == dec["chosen"]["code"], (name, d, r, dec)
            qty, buy = int(r["qty"]), float(r["buy_px"])
            cash -= qty * buy * (1 + FEE)
            equity = cash + qty * close(d, r["code"])
            pos = r
        else:
            equity = cash
        curve.append(equity)
    return curve


def load_original():
    doc = json.loads((ROOT / "results/live/oversold_D_trades_20261203.json").read_text(encoding="utf-8"))
    rows = {r["D"]: r for r in doc["rows"]}
    daily = doc["daily"]
    assert [x["D"] for x in daily] == DAYS
    cash, pos, curve = 100000.0, None, []
    for i, (d, dec) in enumerate(zip(DAYS, daily)):
        if pos:
            cash += pos["qty"] * pos["sell_px"] * (1 - FEE)
            pos = None
        if dec["act"] == "空仓":
            curve.append(cash)
            continue
        r = rows.get(d)
        buy = float(r["buy"]) if r else float(dec["buy"].split()[-1])
        qty = int(r["qty"]) if r else int(cash / (buy * 100)) * 100
        cash -= qty * buy * (1 + FEE)
        curve.append(cash + qty * close(d, dec["code"] if "code" in dec else (r or {"code": "601869"})["code"]))
        if r and dec.get("sell"):
            sell_px = float(dec["sell"].split()[-1])
            pos = {"qty": qty, "sell_px": sell_px}
        else:
            pos = None
    # 最后一笔长飞光纤未卖，原文按12/03收盘估值；上面未保留pos也不影响当日curve。
    return curve


def main():
    series = {
        "当前整套（旧/新D相同）": load_variant("continuous_current"),
        "连续D·拿掉新规则": load_variant("continuous_without_new"),
        "旧D·拿掉新规则": load_variant("fixed_without_new"),
    }
    expected = {"当前整套（旧/新D相同）": 1.1679, "连续D·拿掉新规则": 2.5, "旧D·拿掉新规则": 2.1186}
    for k, v in series.items():
        assert abs(v[-1] / 100000 - expected[k]) < 0.001, (k, v[-1])
    try:
        original = load_original()
        if abs(original[-1] / 100000 - 2.746) < 0.02:
            series["原2.746x留痕（不同口径）"] = original
        else:
            print("原2.746曲线重建偏差过大，不绘制", original[-1] / 100000)
    except Exception as e:
        print("原2.746曲线不绘制：", repr(e))
    colors = {"当前整套（旧/新D相同）": "#338ced", "连续D·拿掉新规则": "#e76624",
              "旧D·拿掉新规则": "#00a888", "原2.746x留痕（不同口径）": "#d28e05"}
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, (ax, bx) = plt.subplots(2, 1, figsize=(17, 11), sharex=True,
                                 gridspec_kw={"height_ratios": [1.55, 1], "hspace": 0.12})
    fig.patch.set_facecolor("#0b0b0b")
    for a in (ax, bx):
        a.set_facecolor("#191919")
        for sp in a.spines.values():
            sp.set_color("#474747"); sp.set_linewidth(0.7)
        a.tick_params(colors="#9c9c9c", labelsize=9)
        a.grid(axis="y", color="#303030", linewidth=0.7, linestyle="-", alpha=0.8)
        a.set_axisbelow(True)
    x = list(range(len(DAYS)))
    for name, vals in series.items():
        y = [v / 100000 for v in vals]
        ax.plot(x, y, color=colors[name], lw=2.0,
                ls="--" if name.startswith("原2.746") else "-", label=f"{name}  {y[-1]:.3f}x")
        ax.scatter([x[-1]], [y[-1]], s=42, color=colors[name], edgecolor="#191919", linewidth=2, zorder=4)
        ax.annotate(f"{y[-1]:.3f}x", (x[-1], y[-1]), xytext=(8, 0), textcoords="offset points",
                    va="center", color="#efefef", fontsize=10, fontweight="bold")
    ax.axhline(1.0, color="#474747", lw=0.8)
    ax.set_xlim(-0.5, len(DAYS) + 3.5)
    ax.set_ylabel("资金倍数（起点1.0x = 10万）", color="#9c9c9c")
    ax.set_title("当前整套信号 as-of 竞争回放 · 逐日资金（10/26–12/03）",
                 color="#efefef", fontsize=17, loc="left", pad=16)
    ax.text(0, 1.015, "含期末未卖持仓收盘估值；虚线为原2.746x留痕，优先级/成交口径不同",
            transform=ax.transAxes, color="#9c9c9c", fontsize=10)
    leg = ax.legend(loc="upper left", ncol=2, frameon=True, fontsize=10)
    leg.get_frame().set_facecolor("#191919"); leg.get_frame().set_edgecolor("#474747")
    for t in leg.get_texts(): t.set_color("#efefef")
    # 每日收益只用三条同引擎曲线，避免原口径虚线混入消融。
    width = 0.25
    for j, name in enumerate(("当前整套（旧/新D相同）", "连续D·拿掉新规则", "旧D·拿掉新规则")):
        vals = series[name]
        rets = [(v / (100000 if i == 0 else vals[i - 1]) - 1) * 100 for i, v in enumerate(vals)]
        bx.bar([i + (j - 1) * (width + 0.025) for i in x], rets, width=width,
               color=colors[name], label=name)
    bx.axhline(0, color="#474747", lw=0.8)
    bx.set_ylabel("每日收益（%）", color="#9c9c9c")
    bx.set_xticks(x)
    bx.set_xticklabels([d[5:] for d in DAYS], rotation=60, ha="right", color="#9c9c9c")
    bx.set_xlim(-0.7, len(DAYS) - 0.1)
    leg2 = bx.legend(loc="upper left", ncol=3, frameon=True, fontsize=9)
    leg2.get_frame().set_facecolor("#191919"); leg2.get_frame().set_edgecolor("#474747")
    for t in leg2.get_texts(): t.set_color("#efefef")
    fig.text(0.01, 0.008, "数据表：daily_equity_step12_20261204.csv · 零token · 全仓单持仓 · 买卖各0.1% · 固定-6%",
             color="#9c9c9c", fontsize=9)
    fig.subplots_adjust(left=0.065, right=0.965, top=0.91, bottom=0.15)
    out = OUT / "daily_equity_step12_20261204.png"
    fig.savefig(out, dpi=150, facecolor=fig.get_facecolor())
    with (OUT / "daily_equity_step12_20261204.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        fields = ["D"] + [f"{k}_equity" for k in series] + [f"{k}_daily_ret" for k in series if not k.startswith("原2.746")]
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader()
        for i, d in enumerate(DAYS):
            row = {"D": d}
            for k, vals in series.items():
                row[f"{k}_equity"] = round(vals[i], 4)
                if not k.startswith("原2.746"):
                    row[f"{k}_daily_ret"] = round((vals[i] / (100000 if i == 0 else vals[i - 1]) - 1) * 100, 5)
            w.writerow(row)
    assert out.stat().st_size > 50000
    print("WROTE", out)
    print("ENDPOINTS", {k: round(v[-1] / 100000, 4) for k, v in series.items()})


if __name__ == "__main__":
    main()
