# -*- coding: utf-8 -*-
"""中国卫星 12/02 炸板后横盘：相似日 + T+1 + KOSPI/NQ/A50 多面板图。
零模型回放；历史资金流接口失败，净流入>2亿仅按用户给定事实标注，不伪造历史过滤。
"""
import collections
import gzip
import json
import math
import statistics
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
MKT = ROOT / "downloads/market"
OUT = ROOT / "results/satellite_study/20261203"
OUT.mkdir(parents=True, exist_ok=True)
CODE, SYM, TODAY = "600118", "sh600118", "2026-12-02"
BG, FG, GRID = "#0e1117", "#efefef", "#303030"
COLORS = {"STK": "#e76624", "KOSPI": "#338ced", "NQ": "#eb6263", "A50": "#9887ef"}
NAMES = {"STK": "中国卫星", "KOSPI": "韩国KOSPI", "NQ": "小型纳指", "A50": "A50期指"}
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False


def load_daily():
    rows = json.loads((ROOT / "downloads/quotes/daily/600118.json").read_text(encoding="utf-8"))["klines"]
    return {r["d"]: r for r in rows if "2026-01-01" <= r["d"] <= TODAY}


def load_minutes():
    out = collections.defaultdict(dict)
    p = MKT / "_minute_hist/sh600118.jsonl"
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("symbol") == SYM:
                out[r["tradeDate"]][r["barTime"][11:16]] = r
    for d in sorted(p.name for p in MKT.glob("2026-*") if p.is_dir() and "2026-10-19" <= p.name <= TODAY):
        for fn in ("kline_minute.jsonl", "kline_minute_extra.jsonl", "kline_minute_live.jsonl"):
            p = MKT / d / fn
            if not p.exists():
                continue
            for l in p.open(encoding="utf-8"):
                if SYM not in l:
                    continue
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                if r.get("symbol") == SYM and r.get("tradeDate") == d:
                    out[d][r["barTime"][11:16]] = r
    # 12/02 live 分钟只有09:48后；用3秒盘口补齐全天，不拿残缺图冒充全天。
    p = MKT / TODAY / "book_snap.jsonl.gz"
    if p.exists():
        with gzip.open(p, "rt", encoding="utf-8", errors="replace") as fh:
            for l in fh:
                if not l.startswith('{"s":"sh600118"'):
                    continue
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                t, px = str(r.get("t") or ""), float(r.get("p") or 0)
                if px <= 0 or not ("09:30:00" <= t <= "15:00:00"):
                    continue
                hm = t[:5]
                out[TODAY][hm] = {"tradeDate": TODAY, "barTime": TODAY + "T" + hm + ":00",
                                  "open": px, "high": px, "low": px, "close": px}
    # 03/02、03/03 由通达信历史分时单独补入；只作研究副本，不改正式行情文件。
    p = OUT / "tdx_600118_20260302_03.json"
    if p.exists():
        raw = json.loads(p.read_text(encoding="utf-8"))
        for d, rows in raw.items():
            ts = []
            x = 9 * 60 + 31
            while x <= 11 * 60 + 30:
                ts.append(f"{x//60:02d}:{x%60:02d}"); x += 1
            x = 13 * 60 + 1
            while x <= 15 * 60:
                ts.append(f"{x//60:02d}:{x%60:02d}"); x += 1
            for t, r in zip(ts, rows):
                px = float(r["price"])
                out[d][t] = {"tradeDate": d, "barTime": d + "T" + t + ":00",
                             "open": px, "high": px, "low": px, "close": px}
    return {d: [out[d][t] for t in sorted(out[d])] for d in out if out[d]}


def panel(day, key):
    out = {}
    p = MKT / day / "panel_minute.jsonl"
    if not p.exists():
        return []
    for l in p.open(encoding="utf-8"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("k") == key and r.get("pct") is not None and str(r.get("ts") or "").startswith(day):
            t = str(r.get("t") or "")[:5]
            if "08:00" <= t <= "15:05":
                out[t] = float(r["pct"])
    return [(t, out[t]) for t in sorted(out)]


def hm(t):
    return int(t[:2]) * 60 + int(t[3:5])


def shape(d, bars, daily):
    if len(bars) < 30 or d not in daily:
        return None
    r = daily[d]
    pc = float(r["c"]) and float(daily[[x for x in sorted(daily) if x < d][-1]]["c"]) if [x for x in sorted(daily) if x < d] else None
    if not pc:
        return None
    limit = round(pc * 1.1 + 1e-9, 2)
    close, op, high, low = float(r["c"]), float(r["o"]), float(r["h"]), float(r["l"])
    if high < limit - 0.005 or close >= limit - 0.005:
        return None
    touch = next((i for i, b in enumerate(bars) if float(b.get("high") or b["close"]) >= limit - 0.005), None)
    touch_approx = False
    if touch is None:
        # TDX历史分时只有分钟价；若分钟价接近但未到涨停，按日内最高分钟近似触板时刻，显式标注。
        mx = max(float(b.get("close") or 0) for b in bars)
        if mx < limit * 0.985:
            return None
        touch = max(range(len(bars)), key=lambda i: float(bars[i].get("close") or 0))
        touch_approx = True
    brk = next((i for i in range(touch + 1, len(bars)) if float(bars[i].get("close") or 0) < limit - 0.005), None)
    if brk is None or len(bars) - brk < 20:
        return None
    post = [(float(b["close"]) / pc - 1) * 100 for b in bars[brk:]]
    allpct = [(float(b["close"]) / pc - 1) * 100 for b in bars]
    dates = sorted(daily)
    i = dates.index(d)
    med_amt = statistics.median(float(x.get("a") or 0) for x in [daily[x] for x in dates[max(0, i-20):i]] if float(x.get("a") or 0) > 0) if i else 0
    prev5 = (float(daily[dates[i-1]]["c"]) / float(daily[dates[i-6]]["c"]) - 1) * 100 if i >= 6 else 0
    f = [(op / pc - 1) * 100, (close / pc - 1) * 100, (low / pc - 1) * 100,
         (close - low) / max(0.01, high - low) * 10,
         touch / max(1, len(bars)-1) * 10, brk / max(1, len(bars)-1) * 10,
         statistics.fmean(post), statistics.pstdev(post) * 5, post[-1] - post[0],
         math.log(max(0.2, float(r.get("a") or 0) / med_amt)) * 3 if med_amt else 0,
         prev5]
    return {"date": d, "f": f, "touch": bars[touch]["barTime"][11:16], "break": bars[brk]["barTime"][11:16],
            "touch_approx": touch_approx,
            "open_pct": f[0], "close_pct": f[1], "low_pct": f[2], "high_pct": (high / pc - 1) * 100,
            "post_mean": statistics.fmean(post), "post_std": statistics.pstdev(post),
            "post_min": min(post), "post_max": max(post), "amount": float(r.get("a") or 0),
            "amount_ratio": float(r.get("a") or 0) / med_amt if med_amt else None,
            "prev5": prev5, "pc": pc, "limit": limit, "curve": list(zip([b["barTime"][11:16] for b in bars], allpct))}


def ext_feat(rows):
    if len(rows) < 10:
        return None
    ys = [v for _, v in rows]
    return [ys[-1], statistics.fmean(ys), statistics.pstdev(ys)]


def outcome(d, r):
    if not r:
        return None
    return {"open": (float(r["o"]) / r["pc"] - 1) * 100, "high": (float(r["h"]) / r["pc"] - 1) * 100,
            "low": (float(r["l"]) / r["pc"] - 1) * 100, "close": (float(r["c"]) / r["pc"] - 1) * 100}


def main():
    daily, mins = load_daily(), load_minutes()
    dates = sorted(daily)
    nxt = {d: dates[i+1] if i+1 < len(dates) else None for i, d in enumerate(dates)}
    today = shape(TODAY, mins.get(TODAY) or [], daily)
    if not today:
        raise RuntimeError("today shape missing")
    ranks = []
    for d in dates:
        if d >= TODAY or not nxt[d] or not mins.get(nxt[d]):
            continue
        s = shape(d, mins.get(d) or [], daily)
        if not s:
            continue
        dsq = sum(w * (a-b) ** 2 for w, a, b in zip(WEIGHTS, today["f"], s["f"])) / sum(WEIGHTS)
        exdet, exdist = {}, []
        for k in ("KOSPI", "NQ", "A50"):
            a, b = ext_feat(panel(TODAY, k)), ext_feat(panel(d, k))
            if a and b:
                v = math.sqrt(sum((x-y) ** 2 for x, y in zip(a, b)) / 3)
                exdet[k] = round(v, 3)
                exdist.append(v)
        # 相似排序只比股票自身形态，外围作为并列情境；避免老案例缺外围分钟时距离口径漂移。
        dist = math.sqrt(dsq)
        ranks.append({"T": d, "T1": nxt[d], "dist": round(dist, 3), "stock_dist": round(math.sqrt(dsq), 3),
                      "ext_complete": len(exdist) == 3,
                      "ext": exdet, "shape": {k: v for k, v in s.items() if k not in ("f", "curve")},
                      "T1_outcome": outcome(nxt[d], {**daily[nxt[d]], "pc": daily[d]["c"]})})
    ranks.sort(key=lambda x: x["dist"])
    if len(ranks) < 2:
        raise RuntimeError(f"similar candidates only {len(ranks)}")
    top = ranks[:5]
    summary = {"today": {k: v for k, v in today.items() if k not in ("f", "curve")},
               "net_inflow_note": "用户给定：12/02净流入超2亿；历史同口径接口失败，未参与相似度过滤",
               "weights": WEIGHTS, "top": top}
    (OUT / "similarity_20261203.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# 中国卫星 12/02 相似日", "", f"今日：开{today['open_pct']:+.2f}% / 高{today['high_pct']:+.2f}% / 收{today['close_pct']:+.2f}%；触板{today['touch']}，炸板{today['break']}；炸板后均值{today['post_mean']:+.2f}%、标准差{today['post_std']:.2f}pp、范围{today['post_min']:+.2f}%~{today['post_max']:+.2f}%。", "",
          "| 排名 | T | T+1 | 距离 | 触板 | 炸板 | T收 | T+1开 | T+1高 | T+1收 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for i, x in enumerate(top):
        o, s = x["T1_outcome"], x["shape"]
        md.append(f"| {i+1} | {x['T']} | {x['T1']} | {x['dist']:.3f} | {s['touch']} | {s['break']} | {s['close_pct']:+.2f}% | {o['open']:+.2f}% | {o['high']:+.2f}% | {o['close']:+.2f}% |")
    (OUT / "summary_20261203.md").write_text("\n".join(md), encoding="utf-8")
    # 图：前三个相似案例，每案左T右T+1；最后今天+待核。
    shape_marks = {x["T"]: x["shape"] for x in top}
    shape_marks[TODAY] = today
    cols = [(x["T"], x["T1"], x["dist"]) for x in top[:3]] + [(TODAY, None, None)]
    fig = plt.figure(figsize=(5.4 * len(cols), 11.5), facecolor=BG)
    gs = fig.add_gridspec(4, 2 * len(cols), hspace=0.42, wspace=0.10)
    series = [("STK", SYM), ("KOSPI", "KOSPI"), ("NQ", "NQ"), ("A50", "A50")]
    for ri, (kind, key) in enumerate(series):
        vals = []
        for T, T1, _ in cols:
            for d in (T, T1):
                if not d:
                    continue
                vals += [v for _, v in (stock_curve(d, daily, mins) if kind == "STK" else panel(d, key))]
        lo, hi = (min(vals), max(vals)) if vals else (-1, 1)
        pad = max(0.4, (hi-lo)*0.08)
        for ci, (T, T1, dist) in enumerate(cols):
            for j, d in enumerate((T, T1)):
                ax = fig.add_subplot(gs[ri, ci*2+j])
                style_ax(ax, kind, NAMES[kind] if ci == 0 and j == 0 else "")
                ax.set_ylim(lo-pad, hi+pad)
                if not d:
                    ax.text(0.5, 0.5, "T+1 12/03 待核", color="#9c9c9c", ha="center", va="center", fontsize=8, transform=ax.transAxes)
                    ax.set_title("T+1 12/03 待核", color="#9c9c9c", fontsize=8)
                    continue
                rows = stock_curve(d, daily, mins) if kind == "STK" else panel(d, key)
                if rows:
                    ax.plot([hm(t) for t, _ in rows], [v for _, v in rows], color=COLORS[kind], lw=1.35)
                    ax.text(0.02, 0.92, f"收 {rows[-1][1]:+.2f}%", transform=ax.transAxes, color=FG, fontsize=7)
                    ax.set_xlim(570 if kind == "STK" else 480, 905)
                    if kind == "STK" and d in shape_marks:
                        sm = shape_marks[d]
                        ax.axvline(hm(sm["touch"]), color="#fbb315", ls=":", lw=0.8)
                        ax.axvline(hm(sm["break"]), color=FG, ls="--", lw=0.7, alpha=0.8)
                        ax.text(hm(sm["touch"]), 0.96, "触", transform=ax.get_xaxis_transform(), color="#fbb315", fontsize=6, ha="center", va="top")
                        ax.text(hm(sm["break"]), 0.96, "炸", transform=ax.get_xaxis_transform(), color=FG, fontsize=6, ha="center", va="top")
                else:
                    ax.text(0.5, 0.5, "缺分钟", color="#9c9c9c", transform=ax.transAxes, ha="center")
                label = ("今天 " if ci == len(cols)-1 and j == 0 else "T " if j == 0 else "T+1 ") + d[5:]
                if ci < len(cols)-1 and j == 0:
                    label += f" d={dist:.2f}"
                ax.set_title(label, color=FG, fontsize=8, pad=3)
    handles = [plt.Line2D([0], [0], color=COLORS[k], lw=2, label=NAMES[k]) for k, _ in series]
    fig.legend(handles=handles, loc="upper right", ncol=4, facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=9)
    fig.suptitle("中国卫星 12/02 触板炸板后横盘：相似日 T / T+1 + KOSPI / 小型纳指 / A50\n"
                 f"今日触板 {today['touch']}、炸板 {today['break']}，炸板后σ={today['post_std']:.2f}pp、收{today['close_pct']:+.2f}%；用户给定净流入超2亿（历史同口径未参与过滤）",
                 color=FG, fontsize=13, y=0.995)
    fig.text(0.5, 0.006, "股票与指数均相对各自昨收%；每行同一纵轴，不使用双轴。距离只比较股票形态；外围并列展示，缺分钟明确留空。",
             color="#9c9c9c", fontsize=9, ha="center")
    fig.tight_layout(rect=[0, 0.025, 1, 0.94])
    out = OUT / "satellite_similar_T_T1_20261203.png"
    fig.savefig(out, dpi=135, facecolor=BG)
    plt.close(fig)
    print("TODAY", json.dumps({k: v for k, v in today.items() if k not in ("f", "curve")}, ensure_ascii=False))
    print("TOP", [(x["T"], x["T1"], x["dist"]) for x in top])
    print("WROTE", out)


WEIGHTS = [0.8, 1.2, 0.5, 0.5, 0.8, 1.0, 1.0, 0.8, 0.8, 0.4, 0.3]


def stock_curve(d, daily, mins):
    if d not in daily or not mins.get(d):
        return []
    dates = sorted(daily)
    i = dates.index(d)
    if i == 0:
        return []
    pc = float(daily[dates[i-1]]["c"])
    return [(b["barTime"][11:16], (float(b["close"])/pc-1)*100) for b in mins[d]]


def style_ax(ax, kind, ylabel):
    ax.set_facecolor(BG)
    ax.tick_params(axis="both", colors="#9c9c9c", labelsize=6)
    ax.grid(alpha=0.18, color=GRID, lw=0.5)
    ax.axhline(0, color="#9c9c9c", ls="--", lw=0.55)
    ax.axvspan(690, 780, color="#263238", alpha=0.25, lw=0)
    ax.set_xticks([570, 630, 690, 780, 840, 900] if kind == "STK" else [480, 570, 630, 690, 780, 900])
    ax.set_xticklabels(["09:30", "10:30", "11:30", "13:00", "14:00", "15:00"] if kind == "STK" else ["08:00", "09:30", "10:30", "11:30", "13:00", "15:00"], fontsize=5.5)
    if ylabel:
        ax.set_ylabel(ylabel, color=FG, fontsize=9)
    for sp in ax.spines.values():
        sp.set_color(GRID)


if __name__ == "__main__":
    main()
