# -*- coding: utf-8 -*-
"""auction_pattern.py — 竞价后规律（2026-11-09 晚用户令；零 token，数据底座）

用户口径（11/9 晚·经 hermes 确认）：
  "竞价后规律：应该用之前那么多 K 线图沉淀下来，不是只算今天的。"

做法：用全市场历史（scen_v2/feat.parquet，2024-01 起 328 万行）按竞价 gap 分档 × 情境（票型/位置/市况），
统计当日最高/最低/收盘 + 次日最高/最低/收盘的分布。样本外可用（历史只到当天）。
产物：downloads/market/auction_pattern.json（按 gap 档 × 票型 × 位置档）
接口：query(gap, typ=None, pos_bin=None, mk_zt=None) → 当日/次日统计
用法：python auction_pattern.py --build
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
FEAT = ROOT / "results" / "kline" / "_scen_v2" / "feat.parquet"
OUT = ROOT / "downloads" / "market" / "auction_pattern.json"
_C = {}

TYPES = ["连板中", "首板", "炸板", "断板", "跌停", "跌停失败", "大涨", "大跌", "箱体震荡", "趋势"]
GAP_BINS = [(-99, -6), (-6, -4), (-4, -2), (-2, -1), (-1, 0), (0, 1), (1, 2), (2, 4), (4, 6), (6, 99)]


def _gap_bin(g):
    if g is None or not np.isfinite(g):
        return None
    for lo, hi in GAP_BINS:
        if lo <= g < hi:
            return f"{lo:+.0f}~{hi:+.0f}" if lo > -99 else f"<{hi:+.0f}"
    return None


def _pos_bin(p):
    if p is None or not np.isfinite(p):
        return None
    return "低(<0.3)" if p < 0.3 else "中(0.3~0.7)" if p < 0.7 else "高(≥0.7)"


def _stat(g):
    out = {"n": int(len(g))}
    for f, name in [("k_hi", "当日最高"), ("k_lo", "当日最低"), ("k_pct", "当日收"), ("p1h", "次日最高"), ("p1c", "次日收")]:
        if f in g and g[f].notna().any():
            q = g[f].dropna().quantile([.25, .5, .75])
            out[name] = [round(float(x), 2) for x in q]
    return out


def build():
    cols = ["symbol", "trade_date", "k_gap", "k_hi", "k_lo", "k_pct", "p1h", "p1c", "typ", "pos20", "mk_zt"]
    df = pd.read_parquet(FEAT, columns=cols)
    df = df[~df["symbol"].str[2:4].isin(["11", "12"])]
    df = df[df["k_gap"].notna() & df["k_hi"].notna()]
    df["gb"] = df["k_gap"].apply(_gap_bin)
    df["pb"] = df["pos20"].apply(_pos_bin)
    df = df[df["gb"].notna()]
    res = {}
    # ① 只按 gap 档
    for gb, g in df.groupby("gb"):
        res.setdefault("全部", {})[gb] = _stat(g)
    # ② gap × 票型
    for (gb, typ), g in df.groupby(["gb", "typ"]):
        if len(g) < 50:
            continue
        res.setdefault("按票型", {}).setdefault(TYPES[int(typ)] if 0 <= int(typ) < len(TYPES) else str(typ), {})[gb] = _stat(g)
    # ③ gap × 位置档
    for (gb, pb), g in df.groupby(["gb", "pb"]):
        if len(g) < 50:
            continue
        res.setdefault("按位置", {}).setdefault(pb, {})[gb] = _stat(g)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8")
    return res


def _load():
    if "d" not in _C:
        try:
            _C["d"] = json.loads(OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _C["d"] = {}
    return _C["d"]


def query(gap, typ=None, pos_bin=None):
    """给定竞价 gap → 当日/次日分布；可按票型 / 位置档细分。"""
    d = _load()
    gb = _gap_bin(gap)
    if not gb:
        return None
    if typ:
        r = (d.get("按票型") or {}).get(typ, {}).get(gb)
        if r:
            return {"条件": f"{typ} · gap {gb}", **r}
    if pos_bin:
        r = (d.get("按位置") or {}).get(pos_bin, {}).get(gb)
        if r:
            return {"条件": f"{pos_bin} · gap {gb}", **r}
    r = (d.get("全部") or {}).get(gb)
    return {"条件": f"全部 · gap {gb}", **r} if r else None


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--gap", type=float)
    a = ap.parse_args()
    if a.build:
        res = build()
        print("写出", OUT, "维度", list(res.keys()))
        for gb, v in sorted((res.get("全部") or {}).items()):
            print(f"  gap {gb}: n={v['n']} 当日高{v.get('当日最高')} 当日低{v.get('当日最低')} 当日收{v.get('当日收')}")
        return 0
    if a.gap is not None:
        print(json.dumps(query(a.gap), ensure_ascii=False, indent=1))
        return 0
    print("用法: --build 或 --gap 1.5")
    return 0


if __name__ == "__main__":
    sys.exit(main())
