# -*- coding: utf-8 -*-
"""pattern_layer.py — 导师形态层: 逐笔 feat 按形态分层 → 次日收益/盈亏(11/4 用户批, 零 token)

为什么: 原沉淀是"09:35 买胜率 X%"(时间导向), 对明天操作没指导; 改成"什么形态→什么结果"(形态导向, 可迁移)。
feat 已含形态量化: 20日位置/量比/昨日涨停/高度/开盘涨幅/均线/换手/龙虎榜;
买单看 r_next(次日收益), 卖单看 pnl(真实盈亏)。
输出: results/mentor_context/pattern_<skill>.md —— 供写进 persona 的形态规则
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/mentor/internal/pattern_layer.py --skill zhiyingjuexin [--skill ...]
"""
import argparse
import json
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "results" / "mentor_context"


def pos_b(p):
    return "未知" if p is None else ("低位<0.3" if p < 0.3 else "中位0.3~0.7" if p < 0.7 else "高位>0.7")


def volr_b(v):
    return "未知" if v is None else ("缩量<0.8" if v < 0.8 else "正常0.8~1.5" if v < 1.5 else "放量>1.5")


def open_b(f):
    o = f.get("open_pct") or 0
    return "高开>3%" if o > 0.03 else "平开-3~3%" if o > -0.03 else "低开<-3%"


def height_b(f):
    h = f.get("H_prev")
    return "未知" if h is None else ("首板/0" if h <= 0 else "2板" if h == 1 else "3板+" if h >= 2 else f"{h}板")


DIMS = [
    ("20日位置", lambda f: pos_b(f.get("pos20_prev")), ["低位<0.3", "中位0.3~0.7", "高位>0.7"]),
    ("量比", lambda f: volr_b(f.get("volr_prev")), ["缩量<0.8", "正常0.8~1.5", "放量>1.5"]),
    ("开盘涨幅", open_b, ["高开>3%", "平开-3~3%", "低开<-3%"]),
    ("昨日涨停", lambda f: "昨日涨停" if f.get("zt_prev") else "昨日未涨停", ["昨日涨停", "昨日未涨停"]),
    ("昨日高度", height_b, ["首板/0", "2板", "3板+"]),
    ("均线", lambda f: "MA20上" if f.get("above_ma20_prev") else "MA20下", ["MA20上", "MA20下"]),
    ("龙虎榜", lambda f: "昨上榜" if f.get("lhb_prev") else "未上榜", ["昨上榜", "未上榜"]),
]


def stat(xs):
    n = len(xs)
    if n < 5:
        return None
    return {"n": n, "med": st.median(xs), "mean": sum(xs) / n,
            "win": sum(1 for x in xs if x > 0) / n * 100}


def analyze(skill):
    f = ROOT / "skills" / f"{skill}-skill" / "persona" / "cases_auto.jsonl"
    if not f.exists():
        return None
    rows = [json.loads(l) for l in f.open(encoding="utf-8", errors="replace") if l.strip()]
    buys = [r for r in rows if r.get("side") == "买" and (r.get("result") or {}).get("r_next") is not None]
    sells = [r for r in rows if r.get("side") == "卖" and (r.get("result") or {}).get("pnl") is not None]
    L = [f"# {skill} 形态层(买单看次日收益 r_next, 卖单看真实盈亏 pnl)", ""]
    L.append(f"- 逐笔 {len(rows)} 条: 买(有次日收益) {len(buys)} / 卖(有盈亏) {len(sells)}")
    L.append("")
    L.append("## 买单: 什么形态买 → 次日表现")
    L.append("")
    for name, fn, buckets in DIMS:
        L.append(f"### {name}")
        L.append("")
        L.append("| 形态 | n | 次日中位 | 次日均值 | 次日胜率 |")
        L.append("|---|---:|---:|---:|---:|")
        for k in buckets:
            xs = [r["result"]["r_next"] * 100 for r in buys if fn(r.get("feat") or {}) == k]
            s = stat(xs)
            if s:
                L.append(f"| {k} | {s['n']} | {s['med']:+.2f}% | {s['mean']:+.2f}% | {s['win']:.0f}% |")
        L.append("")
    if sells:
        L.append("## 卖单: 什么形态卖 → 真实盈亏")
        L.append("")
        for name, fn, buckets in DIMS[:4]:
            L.append(f"### {name}")
            L.append("")
            L.append("| 形态 | n | 盈亏中位 | 盈亏均值 | 胜率 |")
            L.append("|---|---:|---:|---:|---:|")
            for k in buckets:
                xs = [r["result"]["pnl"] * 100 for r in sells if fn(r.get("feat") or {}) == k]
                s = stat(xs)
                if s:
                    L.append(f"| {k} | {s['n']} | {s['med']:+.2f}% | {s['mean']:+.2f}% | {s['win']:.0f}% |")
            L.append("")
    # 最强/最弱形态(买单, 样本>=10)
    best = []
    for name, fn, buckets in DIMS:
        for k in buckets:
            xs = [r["result"]["r_next"] * 100 for r in buys if fn(r.get("feat") or {}) == k]
            s = stat(xs)
            if s and s["n"] >= 10:
                best.append((s["mean"], s["n"], f"{name}={k}"))
    if best:
        best.sort(reverse=True)
        L.append("## 最强/最弱形态(买单, n>=10)")
        L.append("")
        for mean, n, lbl in best[:3]:
            L.append(f"- 强: {lbl} n={n} 次日均值 {mean:+.2f}%")
        for mean, n, lbl in best[-3:]:
            L.append(f"- 弱: {lbl} n={n} 次日均值 {mean:+.2f}%")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", action="append", required=True)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for s in a.skill:
        md = analyze(s)
        if not md:
            print(f"{s}: 无 cases_auto.jsonl, 跳过")
            continue
        f = OUT / f"pattern_{s}.md"
        f.write_text(md + "\n", encoding="utf-8")
        print(f"{s}: → {f}")


if __name__ == "__main__":
    main()
