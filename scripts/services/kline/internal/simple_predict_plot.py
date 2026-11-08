# -*- coding: utf-8 -*-
"""simple_predict_plot.py — 用行情库直接画正确的预测图（11/3：旧生成器日K/分时内容错配，先用这个可靠兜底）。

日K=蜡烛图（近30日真实 + 预测1日，用 scen_v2 top1 的"套到本票的价格"开高低收）；
分时=今日真实分钟线 + 明日预测路径（开→低→高→收插值，标"示意"，不冒充真实分钟）。
用法: C:/Users/admin/anaconda3/python.exe -X utf8 scripts/services/kline/internal/simple_predict_plot.py --code 002696 --date 2026-11-02
"""
import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "kline" / "internal"))
import morning_push as MP  # noqa: E402
import draw_future as DF  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def days(code, day, n=30):
    out = []
    for d in sorted((ROOT / "downloads" / "market").glob("20*")):
        if d.name > day:
            continue
        f = d / "kline_day.jsonl"
        if not f.exists():
            continue
        for l in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if str(r.get("symbol") or "").endswith(code):
                out.append(r)
    return out[-n:]


def minutes(code, day):
    out = {}
    for name in ("kline_minute.jsonl", "kline_minute_live.jsonl"):
        f = ROOT / "downloads" / "market" / day / name
        if not f.exists():
            continue
        for l in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if str(r.get("symbol") or "").endswith(code):
                out[r["barTime"][11:16]] = float(r["close"])
    return sorted(out.items())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True)
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    d = MP.scen(a.code, a.date)
    assert d and d.get("top3_单日"), "预测为空"
    top = d["top3_单日"][0]
    pred = top["代表样本"]["套到本票的价格"][0]
    close = d["收盘"]
    name = d.get("name") or a.code
    outdir = ROOT / "results" / "kline" / "_simple"
    outdir.mkdir(parents=True, exist_ok=True)

    # 日K蜡烛
    ks = days(a.code, a.date)
    assert ks, "无日线"
    fig, ax = plt.subplots(figsize=(10, 5.5), facecolor="#15171c")
    ax.set_facecolor("#15171c")
    for i, r in enumerate(ks):
        o, h, l, c = r["open"], r["high"], r["low"], r["close"]
        col = "#e05a5a" if c >= o else "#3fb0a5"
        ax.plot([i, i], [l, h], color=col, lw=0.8)
        ax.add_patch(Rectangle((i - 0.32, min(o, c)), 0.64, max(abs(c - o), 1e-4), facecolor=col, edgecolor=col))
    i = len(ks)
    o, h, l, c = pred["o"], pred["h"], pred["l"], pred["c"]
    col = "#e0a05a"
    ax.plot([i, i], [l, h], color=col, lw=1.0, linestyle="--")
    ax.add_patch(Rectangle((i - 0.32, min(o, c)), 0.64, max(abs(c - o), 1e-4), facecolor="none", edgecolor=col, linestyle="--"))
    ax.axvline(i - 0.5, color="#888", linestyle=":", lw=0.8)
    ax.text(i - 0.4, h, f"预测 {top['名']} {top['概率']}%", color=col, fontsize=10)
    ax.set_title(f"{name}({a.code}) 日K · 截至 {a.date} 收 {close} · 预测1日(蜡烛)", color="#ddd")
    ax.tick_params(colors="#aaa")
    for s in ax.spines.values():
        s.set_color("#444")
    fig.tight_layout()
    daily = outdir / f"{a.code}_daily.png"
    fig.savefig(daily, dpi=140, facecolor=fig.get_facecolor())
    plt.close(fig)

    # 分时：今日真实分钟 + 明日预测示意路径
    ms = minutes(a.code, a.date)
    fig, ax = plt.subplots(figsize=(10, 4.8), facecolor="#15171c")
    ax.set_facecolor("#15171c")
    if ms:
        ax.plot(range(len(ms)), [v for _, v in ms], color="#eee", lw=1.1, label=f"{a.date} 真实分时")
    x0 = len(ms)
    path = [pred["o"], pred["l"], pred["h"], pred["c"]]
    ax.plot(range(x0, x0 + 4), path, color="#e0a05a", lw=1.4, marker="o", label=f"明日预测({top['名']} {top['概率']}%, 开低高收示意)")
    ax.axvline(x0 - 0.5, color="#888", linestyle=":", lw=0.8)
    ax.set_title(f"{name}({a.code}) 分时 · 今日真实分钟 + 明日预测(非真实分钟)", color="#ddd")
    ax.tick_params(colors="#aaa")
    ax.legend(facecolor="#222", labelcolor="#ddd")
    for s in ax.spines.values():
        s.set_color("#444")
    fig.tight_layout()
    intra = outdir / f"{a.code}_intra.png"
    fig.savefig(intra, dpi=140, facecolor=fig.get_facecolor())
    plt.close(fig)
    print(json.dumps({"daily": str(daily), "intra": str(intra), "top": top["名"], "prob": top["概率"], "pred": pred}, ensure_ascii=False))


if __name__ == "__main__":
    main()
