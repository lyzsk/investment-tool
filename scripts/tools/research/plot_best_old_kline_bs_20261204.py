# -*- coding: utf-8 -*-
"""plot_best_old_kline_bs_20261204.py — 最佳候选每笔交易的日K B/S时间标注。"""
import json
import math
import sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_granularity_replay as R  # noqa: E402
import oversold_fill as O  # noqa: E402

SRC = ROOT / "results/_replay/current_live_asof_delivery_20261204"
TODAY = "2026-12-04"


def sym(c):
    return R.sym(c)


def current_bar(code):
    if code == "601869":
        doc = json.loads((SRC / "tencent_601869_20261204_minute.json").read_text(encoding="utf-8"))
        raw = doc["data"]["sh601869"]["data"]["data"]
        vals = [(x.split()[0], float(x.split()[1])) for x in raw]
        op = vals[0][1]; cl = vals[-1][1]
        return {"tradeDate": TODAY, "open": op, "high": max(x[1] for x in vals),
                "low": min(x[1] for x in vals), "close": cl, "volume": 0, "amount": 0}
    bars = O.load_minute(TODAY).get(code) or {}
    if not bars:
        return None
    bs = [bars[k] for k in sorted(bars)]
    return {"tradeDate": TODAY, "open": float(bs[0]["open"]), "high": max(float(x["high"]) for x in bs),
            "low": min(float(x["low"]) for x in bs), "close": float(bs[-1]["close"]),
            "volume": sum(float(x.get("volume") or 0) for x in bs), "amount": sum(float(x.get("amount") or 0) for x in bs)}


def main():
    trades = json.loads((SRC / "best_old_extended_trades.json").read_text(encoding="utf-8"))
    assert len(trades) == 20, len(trades)
    wanted = {sym(r["code"]) for r in trades}
    hist = {s: [] for s in wanted}
    for p in sorted((ROOT / "downloads/market").glob("20??-??-??")):
        if p.name > TODAY or not (p / "kline_day.jsonl").exists():
            continue
        for line in (p / "kline_day.jsonl").open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            s = str(r.get("symbol") or "")
            if s in wanted and r.get("close") is not None:
                hist[s].append(r)
    for r in trades:
        s = sym(r["code"])
        if r["buy_date"] == TODAY or r.get("sell_date") == TODAY:
            b = current_bar(r["code"])
            if b:
                hist[s] = [x for x in hist[s] if str(x.get("tradeDate")) < TODAY] + [b]
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    ncols, nrows = 3, math.ceil(len(trades) / 3)
    fig, axes = plt.subplots(nrows, ncols, figsize=(19, 25))
    fig.patch.set_facecolor("#0b0f14")
    marked_b = marked_s = 0
    for i, (ax, tr) in enumerate(zip(axes.flat, trades)):
        ax.set_facecolor("#0e141b")
        code, name = tr["code"], tr["name"]
        end = TODAY if tr.get("status") == "open_intraday" else tr["sell_date"]
        rows = [x for x in hist[sym(code)] if str(x.get("tradeDate")) <= end]
        assert rows, (code, end)
        rows = rows[-42:]
        dates = [str(x["tradeDate"]) for x in rows]
        opens = [float(x["open"]) for x in rows]; highs = [float(x["high"]) for x in rows]
        lows = [float(x["low"]) for x in rows]; closes = [float(x["close"]) for x in rows]
        for j, (op, hi, lo, cl) in enumerate(zip(opens, highs, lows, closes)):
            col = "#ef5350" if cl >= op else "#26c6da"
            ax.vlines(j, lo, hi, color=col, lw=0.8)
            ax.add_patch(Rectangle((j - 0.30, min(op, cl)), 0.60, max(abs(cl - op), max(closes) * 0.0005),
                                   facecolor=col if cl < op else "none", edgecolor=col, lw=0.8))
        for n, col in ((5, "#eeeeee"), (10, "#ffd54f"), (20, "#ba68c8")):
            ma = [sum(closes[max(0, j - n + 1):j + 1]) / len(closes[max(0, j - n + 1):j + 1]) for j in range(len(closes))]
            ax.plot(range(len(rows)), ma, color=col, lw=0.8, alpha=0.9)
        lo, hi = min(lows), max(highs); pad = (hi - lo) * 0.22 or hi * 0.03
        ax.set_ylim(lo - pad * 0.55, hi + pad)
        bd = tr["buy_date"]
        if bd in dates:
            j = dates.index(bd); px = float(tr["buy_px"])
            ax.scatter([j], [px], marker="^", s=60, color="#ff5252", edgecolor="#0e141b", zorder=6)
            label = f"B {bd[5:]} {tr.get('buy_bar', '')}\n{px:.3f}"
            ax.annotate(label, (j, px), xytext=(j - 5.5, lo - pad * 0.32), color="#ff8a80", fontsize=8,
                        arrowprops={"arrowstyle": "->", "color": "#ff5252", "lw": 0.9},
                        bbox={"boxstyle": "round,pad=0.2", "fc": "#0e141b", "ec": "#ff5252", "alpha": 0.9})
            marked_b += 1
        sd = TODAY if tr.get("status") == "open_intraday" else tr["sell_date"]
        if sd in dates:
            j = dates.index(sd); px = float(tr["sell_px"])
            if tr.get("status") == "open_intraday":
                ax.scatter([j], [px], marker="o", s=45, color="#ffd54f", edgecolor="#0e141b", zorder=6)
                lab = f"盘中 {tr['sell_t']}\n{px:.3f}"; col = "#ffd54f"
            else:
                ax.scatter([j], [px], marker="v", s=60, color="#40c4ff", edgecolor="#0e141b", zorder=6)
                lab = f"S {sd[5:]} {tr['sell_t']}\n{px:.3f}"; col = "#40c4ff"; marked_s += 1
            ax.annotate(lab, (j, px), xytext=(j - 1.5, hi + pad * 0.62), color=col, fontsize=8,
                        arrowprops={"arrowstyle": "->", "color": col, "lw": 0.9},
                        bbox={"boxstyle": "round,pad=0.2", "fc": "#0e141b", "ec": col, "alpha": 0.9})
        ret = float(tr["ret_net"])
        ax.set_title(f"{tr['buy_date'][5:]} {name}({code}) {tr['sig']}  {ret:+.2f}%", color="#e0e0e0", fontsize=10, pad=5)
        ticks = sorted(set([0, len(rows) // 2, len(rows) - 1]))
        ax.set_xticks(ticks); ax.set_xticklabels([dates[j][5:] for j in ticks], color="#9c9c9c", fontsize=7)
        ax.tick_params(axis="y", colors="#9c9c9c", labelsize=7)
        ax.grid(color="#263238", lw=0.5, alpha=0.65)
        for sp in ax.spines.values(): sp.set_color("#37474f")
    for ax in list(axes.flat)[len(trades):]: ax.axis("off")
    fig.suptitle("纯旧G2/V3最佳候选 · 每笔交易日K B/S与时间价格（12/04保利联合为盘中，未卖）",
                 color="#e0e0e0", fontsize=16, y=0.995)
    fig.text(0.01, 0.005, "红▲=买入B（买入分钟/价格） · 蓝▼=T+1卖出S（时间/价格） · 黄点=盘中估值 · MA5白/MA10黄/MA20紫",
             color="#9c9c9c", fontsize=10)
    fig.tight_layout(rect=[0, 0.012, 1, 0.988], h_pad=1.8, w_pad=1.2)
    out = SRC / "best_old_kline_bs_20261026_20261204.png"
    fig.savefig(out, dpi=160, facecolor=fig.get_facecolor())
    assert marked_b == len(trades) and marked_s == len(trades) - 1, (marked_b, marked_s)
    print("WROTE", out, "B", marked_b, "S", marked_s, "open", 1)


if __name__ == "__main__":
    main()
