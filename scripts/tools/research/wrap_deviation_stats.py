# -*- coding: utf-8 -*-
"""wrap_deviation_stats.py — U53 口径“绕异动”后的次日分布（零 token；2026-11-22 重算）

U53 口径（用户 11/13 指出，旧 d10 每日偏离相加 / d30 端点涨幅均作废）：
  偏离 = 个股区间复利涨幅 − 对应指数区间复利涨幅
  1~N 日滚动取最大；d10 看 1~10 日最大偏离 ∈ [90,100)，d30 看 1~30 日最大 ∈ [190,200)
  当天为波段首次进入该带；指数按市场：沪主板 sh000002 / 深主板 sz399107 /
  创业板 sz399102 / 科创 sh000688。只用区间收盘，不用未来数据。

次日统计：开盘缺口 / 收盘 / 最高 / 最低（相对绕异动日收盘）。
输出：docs/review/wrap_deviation_20261122.md
用法：scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/wrap_deviation_stats.py
"""
import glob
import json
import os
import statistics as st
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
H = ROOT / "downloads" / "market" / "history" / "kline_day"
OUT = ROOT / "docs" / "review" / "wrap_deviation_20261122.md"


def series(sym):
    rows = []
    f = H / f"{sym}.jsonl"
    if not f.exists():
        return rows
    for line in f.open(encoding="utf-8"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        rows.append(o)
    return rows


def pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def index_sym(sym):
    code = sym[2:] if len(sym) > 2 else sym
    if code.startswith("6"):
        return "sh000002"
    if code.startswith(("300", "301")):
        return "sz399102"
    if code.startswith(("688", "689")):
        return "sh000688"
    return "sz399107"


def dist(vals):
    if not vals:
        return {}
    s = sorted(vals)
    n = len(s)

    def q(p):
        return s[min(n - 1, max(0, int(round((n - 1) * p))))]

    return {
        "n": n,
        "mean": round(st.mean(s), 2),
        "median": round(st.median(s), 2),
        "p25": round(q(0.25), 2),
        "p75": round(q(0.75), 2),
        "pos": round(100 * sum(1 for x in s if x > 0) / n, 1),
        "ge5": round(100 * sum(1 for x in s if x >= 5) / n, 1),
        "ge95": round(100 * sum(1 for x in s if x >= 9.5) / n, 1),
    }


def rolling_max_dev(closes, idx_closes, win):
    """1~win 日最大偏离（个股区间复利涨幅 − 指数区间复利涨幅）."""
    n = len(closes)
    dev = np.full(n, -1e9, dtype=float)
    for k in range(1, min(win, n - 1) + 1):
        r = (closes[k:] / closes[:-k] - 1) * 100 - (idx_closes[k:] / idx_closes[:-k] - 1) * 100
        dev[k:] = np.maximum(dev[k:], r)
    return dev


def main():
    idx_all = {s: {o["tradeDate"]: o["close"] for o in series(s)}
               for s in ("sh000002", "sz399107", "sz399102", "sh000688")}

    panels = {"d10": [], "d30": []}
    files = [f for f in glob.glob(str(H / "*.jsonl"))
             if os.path.basename(f)[:2] in ("sh", "sz", "bj")
             and not os.path.basename(f).startswith(("sh000", "sz399"))]
    for f in files:
        sym = os.path.basename(f)[:-6]
        rows = series(sym)
        if len(rows) < 40:
            continue
        isym = index_sym(sym)
        imap = idx_all.get(isym) or {}
        rows = [r for r in rows if r.get("tradeDate") in imap and r.get("close")]
        if len(rows) < 40:
            continue
        dates = [r["tradeDate"] for r in rows]
        closes = np.array([float(r["close"]) for r in rows], dtype=float)
        idx_closes = np.array([float(imap[d]) for d in dates], dtype=float)
        day_ret = []
        prev = None
        for r in rows:
            pc = r.get("preClose") or prev
            day_ret.append(pct(float(r["close"]), float(pc)) if pc else 0.0)
            prev = float(r["close"])

        for name, win, lo, hi in (("d10", 10, 90.0, 100.0), ("d30", 30, 190.0, 200.0)):
            dev = rolling_max_dev(closes, idx_closes, win)
            inband = (dev >= lo) & (dev < hi)
            prev_in = np.concatenate([[False], inband[:-1]])
            first = inband & (~prev_in) & (np.arange(len(rows)) >= win)
            for i in np.where(first)[0]:
                if i + 1 >= len(rows):
                    continue
                nxt = rows[i + 1]
                panels[name].append({
                    "sym": sym, "d": dates[i],
                    "day_ret": round(day_ret[i], 2), "dev": round(float(dev[i]), 2),
                    "index": isym,
                    "open_gap": round(pct(float(nxt["open"]), float(closes[i])), 2),
                    "close_ret": round(pct(float(nxt["close"]), float(closes[i])), 2),
                    "high_ret": round(pct(float(nxt["high"]), float(closes[i])), 2),
                    "low_ret": round(pct(float(nxt["low"]), float(closes[i])), 2),
                    "idx_ret": round(pct(float(idx_closes[i + 1]), float(idx_closes[i])), 2),
                })
        if len(panels["d10"]) + len(panels["d30"]) > 200000:
            break

    lines = ["# U53 绕异动后的次日分布（零 token 历史统计，2026-11-22 重算）", "",
             "- 口径：偏离 = 个股区间复利涨幅 − 对应指数区间复利涨幅；1~N 日滚动取最大，不是端点涨幅、不是每日偏离相加。",
             "- d10：1~10 日最大偏离 ∈ [90,100)；d30：1~30 日最大偏离 ∈ [190,200)；同一波段只记首次进入。",
             "- 指数：沪主板 sh000002 / 深主板 sz399107 / 创业板 sz399102 / 科创 sh000688。", ""]
    for name, label in (("d10", "d10 绕异动（1~10 日最大偏离 90~100%）"),
                        ("d30", "d30 绕异动（1~30 日最大偏离 190~200%）")):
        R = panels[name]
        lines.append(f"## {label}")
        lines.append(f"- 样本 n={len(R)}（2018 起全市场；同一只票同一波段只记首次进入）")
        if not R:
            lines.append("")
            continue
        for k, lab in (("open_gap", "次日开盘缺口"), ("close_ret", "次日收盘"),
                       ("high_ret", "次日最高"), ("low_ret", "次日最低")):
            d = dist([x[k] for x in R])
            lines.append(f"- {lab}: 中位 {d['median']}% · 均值 {d['mean']}% · P25 {d['p25']}% · P75 {d['p75']}% · >0 {d['pos']}% · ≥+5% {d['ge5']}% · ≥+9.5% {d['ge95']}%")
        for lab, cond in (("绕异动日涨停(≥9.5%)", lambda x: x["day_ret"] >= 9.5),
                          ("绕异动日小涨(0~9.5%)", lambda x: 0 <= x["day_ret"] < 9.5),
                          ("绕异动日下跌(<0)", lambda x: x["day_ret"] < 0),
                          ("次日大盘涨", lambda x: x["idx_ret"] > 0),
                          ("次日大盘跌", lambda x: x["idx_ret"] <= 0)):
            sub = [x for x in R if cond(x)]
            if len(sub) < 5:
                continue
            d = dist([x["close_ret"] for x in sub])
            lines.append(f"  - {lab}: n={d['n']} · 次日收盘中位 {d['median']}% · >0 {d['pos']}% · ≥+5% {d['ge5']}%")
        lines.append("- 最近 8 个样本：")
        for x in R[-8:]:
            lines.append(f"  - {x['d']} {x['sym']} 绕异动日 {x['day_ret']:+.2f}% · 最大偏离 {x['dev']:+.2f}% → 次日 开{x['open_gap']:+.2f}% 收{x['close_ret']:+.2f}% 高{x['high_ret']:+.2f}% 低{x['low_ret']:+.2f}%（{x['index']} {x['idx_ret']:+.2f}%）")
        lines.append("")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("wrote", OUT)
    for name in ("d10", "d30"):
        R = panels[name]
        if R:
            print(name, "n=", len(R), "次日收盘", dist([x["close_ret"] for x in R]))


if __name__ == "__main__":
    main()
