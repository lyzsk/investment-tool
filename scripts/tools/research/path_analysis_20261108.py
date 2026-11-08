# -*- coding: utf-8 -*-
"""path_analysis_20261108.py — T+1 路径分析（深V / 冲高回落 / 单边 / 跳水）

用 downloads/market/_minute_hist/<sym>.jsonl（补的 60 只票 + 原有）对 signals.jsonl 的 T+1 日做路径分类：
  低点时间 < 高点时间 → 先低后高（深V/反包）
  高点时间 < 低点时间 → 先高后低（冲高回落）
  低点最早且高点最后 → 单边上涨；高点最早且低点最后 → 跳水
输出每类的 n / 最高中位 / 最低中位 / 高点时间 / 收盘中位。
跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/path_analysis_20261108.py
"""
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
HIST = ROOT / "downloads" / "market" / "_minute_hist"
LIVE = ROOT / "results" / "_live"
DAILY = ROOT / "downloads" / "quotes" / "daily"
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))

_CACHE = {}


def load_hist(sym):
    if sym in _CACHE:
        return _CACHE[sym]
    f = HIST / f"{sym}.jsonl"
    by = defaultdict(list)
    if f.exists():
        for line in f.open(encoding="utf-8"):
            try:
                j = json.loads(line)
            except ValueError:
                continue
            by[j.get("tradeDate")].append(j)
    for v in by.values():
        v.sort(key=lambda x: str(x.get("barTime") or ""))
    _CACHE[sym] = by
    return by


def sym_of(code):
    return ("sh" if str(code).startswith(("6", "11", "5")) else "sz") + str(code)


def next_days():
    """信号日 → 下一个交易日（用日线日历）"""
    return None


def main():
    days = sorted({p.parent.name for p in LIVE.glob("*/signals.jsonl")})
    daily = {}
    for code in set():
        pass
    rows = []
    for f in sorted(LIVE.glob("*/signals.jsonl")):
        D = f.parent.name
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            code, px = e.get("code"), e.get("px")
            if not code or not px:
                continue
            by = load_hist(sym_of(code))
            ds = sorted(d for d in by if d > D)
            if not ds:
                continue
            d1 = ds[0]
            bars = by[d1]
            if len(bars) < 10:
                continue
            try:
                lows = [(i, float(b["low"]), str(b["barTime"])[11:16]) for i, b in enumerate(bars)]
                highs = [(i, float(b["high"]), str(b["barTime"])[11:16]) for i, b in enumerate(bars)]
            except (KeyError, TypeError, ValueError):
                continue
            li, lo, lt = min(lows, key=lambda x: x[1])
            hi_i, hi, ht = max(highs, key=lambda x: x[1])
            # 路径分类
            if hi - lo < 1.0:
                tag = "横盘"
            elif li < hi_i:
                tag = "深V" if lo < 0 else "先低后高"
            elif hi_i < li:
                tag = "冲高回落" if hi > 0 else "先高后低"
            else:
                tag = "其他"
            close = float(bars[-1].get("close") or px)
            rows.append({
                "D": D, "d1": d1, "code": code, "sig": e.get("sig"), "px": float(px),
                "tag": tag,
                "hi": (hi / float(px) - 1) * 100,
                "lo": (lo / float(px) - 1) * 100,
                "rc": (close / float(px) - 1) * 100,
                "ht": ht, "lt": lt,
                "bars": len(bars),
            })

    print(f"样本 {len(rows)}（有分钟线的票）")
    g = defaultdict(list)
    for r in rows:
        g[r["tag"]].append(r)
    print("\n路径      n    最高中位   最低中位   收盘中位   高点时间中位   低点时间中位")
    for tag in ("深V", "先低后高", "冲高回落", "先高后低", "横盘", "其他"):
        rs = g.get(tag) or []
        if len(rs) < 3:
            continue
        print("%-8s %4d %+8.2f %+8.2f %+8.2f   %s   %s" % (
            tag, len(rs),
            median(r["hi"] for r in rs), median(r["lo"] for r in rs), median(r["rc"] for r in rs),
            sorted(r["ht"] for r in rs)[len(rs) // 2], sorted(r["lt"] for r in rs)[len(rs) // 2]))

    # 重点：深V 的低点深度 vs 最终高点
    dv = g.get("深V") or []
    if dv:
        print("\n深V 样本 n=%d:" % len(dv))
        print("  低点中位 %.2f%% · 高点中位 %.2f%% · 从低点到高点中位 %.2f%%" % (
            median(r["lo"] for r in dv), median(r["hi"] for r in dv),
            median(r["hi"] - r["lo"] for r in dv)))


if __name__ == "__main__":
    main()
