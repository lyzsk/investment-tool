# -*- coding: utf-8 -*-
"""t1_order.py — T+1 先后顺序统计（2026-11-10；零 token）

用户令：T+1 不是只看收盘，要看「先冲高 vs 先回踩」「冲高后回落 vs 走强」。
数据：分钟线（downloads/market/<D>/kline_minute.jsonl，10/13 之后有）。
产物：downloads/market/regime/t1_order.json
用法：python t1_order.py --build
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"
OUT = MKT / "regime" / "t1_order.json"


def _load_day_minute(D):
    """{code: [{t, high, low, close}]}"""
    f = MKT / D / "kline_minute.jsonl"
    out = defaultdict(list)
    if not f.exists():
        return out
    for line in f.open(encoding="utf-8", errors="replace"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        c = o.get("symbol", "")[-6:]
        if c[:2] in ("11", "12"):
            continue
        out[c].append({"t": o["barTime"][11:16], "h": o.get("high"), "l": o.get("low"), "c": o.get("close")})
    for c in out:
        out[c].sort(key=lambda x: x["t"])
    return out


def analyze_day(D):
    """单日所有票的先后顺序"""
    bars = _load_day_minute(D)
    res = {}
    for code, b in bars.items():
        if len(b) < 30:
            continue
        highs = [x["h"] for x in b if x["h"] is not None]
        if not highs:
            continue
        hi_idx = highs.index(max(highs))
        hi = highs[hi_idx]
        close = b[-1]["c"]
        # 前 30 分钟（09:30-10:00）最高
        first30 = [x["h"] for x in b if x["t"] <= "10:00" and x["h"] is not None]
        first30_hi = max(first30) if first30 else None
        # 冲高后回落幅度
        after_hi = [x["c"] for x in b[hi_idx:] if x["c"] is not None]
        pullback = (close / hi - 1) * 100 if hi and close else None
        res[code] = {
            "high_time": b[hi_idx]["t"],
            "first30_high": round(first30_hi, 2) if first30_hi else None,
            "high": round(hi, 2) if hi else None,
            "close": round(close, 2) if close else None,
            "pullback": round(pullback, 2) if pullback is not None else None,
            "hi_in_first30": bool(first30_hi and hi and abs(hi - first30_hi) < 1e-6),
        }
    return res


def build():
    days = sorted(p.name for p in MKT.iterdir() if p.is_dir() and p.name[:2] == "20" and (p / "kline_minute.jsonl").exists())
    out = {}
    for d in days:
        out[d] = analyze_day(d)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    return out


def _load():
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def query(code, D):
    """给定票+日期 → 当日先后顺序"""
    return (_load().get(D) or {}).get(code)


def stats(days=None):
    """汇总：最高点在前30分钟的比例 / 冲高后回落/走强比例"""
    d = _load()
    rows = []
    for day, codes in d.items():
        if days and day not in days:
            continue
        for c, v in codes.items():
            if v.get("pullback") is not None:
                rows.append(v)
    if not rows:
        return {}
    n = len(rows)
    first30 = sum(1 for r in rows if r.get("hi_in_first30")) / n * 100
    pull = [r["pullback"] for r in rows]
    return {
        "n": n,
        "最高点在前30分钟比例": round(first30, 1),
        "冲高后回落均值": round(sum(pull) / len(pull), 2),
        "冲高后回落中位": round(sorted(pull)[len(pull) // 2], 2),
        "冲高后继续走强比例(pullback>-1%)": round(sum(1 for x in pull if x > -1) / len(pull) * 100, 1),
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    a = ap.parse_args()
    if a.build:
        out = build()
        print("写出", OUT, "天数", len(out))
        s = stats()
        print("汇总:", s)
        return 0
    print("用法: --build")
    return 0


if __name__ == "__main__":
    sys.exit(main())
