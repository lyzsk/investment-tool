# -*- coding: utf-8 -*-
"""regime_intraday.py — 大盘日内形态（2026-11-09 晚用户令；零 token，数据底座）

为什么：regime_day 只有收盘涨跌（分化/普跌/普涨/冰点），看不出"今天 10:06 冲高后单边回落"这种日内形态。
本文件用指数分钟线（downloads/market/<D>/kline_minute.jsonl 的 sh000001/sz399001/sz399006）算每日大盘 path_tag。

产物：downloads/market/regime/regime_intraday.json
  {日期: {"上证": {...}, "深成": {...}, "创业板": {...}, "market_tag": "...", "分水岭": "10:06"}}
接口：get(D) / prev(D) / tag(D)（给 signals / 盯盘 md / 自选推荐 / paper 共用）

分类（与 signal_context.intraday_path 同口径）：
  横盘 / 深V / 冲高回落 / 单边上涨 / 跳水 / 其他 / 未知
用法：scripts/.venv/Scripts/python.exe -X utf8 scripts/services/market/internal/regime_intraday.py
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"
OUT = MKT / "regime" / "regime_intraday.json"
IDX = {"sh000001": "上证", "sz399001": "深成", "sz399006": "创业板"}
_C = {}


def _tag(bars, prev_close=None):
    """bars: [{barTime, open, high, low, close}] → dict(tag, 分水岭, 日高%, 日低%, 收盘%)
    基准优先用昨收（能看到高开）；没有昨收才退到第一根 open。"""
    if not bars:
        return None
    base = float(prev_close or 0) or float(bars[0].get("open") or 0)
    if base <= 0:
        return None
    highs = [float(b.get("high") or base) for b in bars]
    lows = [float(b.get("low") or base) for b in bars]
    closes = [float(b.get("close") or base) for b in bars]
    hi, lo = max(highs), min(lows)
    hi_i = highs.index(hi)
    lo_i = lows.index(lo)
    end = closes[-1]
    rel_hi = (hi / base - 1) * 100
    rel_lo = (lo / base - 1) * 100
    rel_end = (end / base - 1) * 100
    rng = rel_hi - rel_lo
    if rng < 0.3:
        tag = "横盘"
    elif lo_i < len(bars) * 0.4 and rel_lo < -0.3 and rel_end >= rel_lo + rng * 0.5:
        tag = "深V"
    elif hi_i < len(bars) * 0.4 and rel_hi > 0.3 and rel_end <= rel_hi - rng * 0.5:
        tag = "冲高回落"
    elif rel_end >= rel_hi - 0.1 and rel_hi > 0.3:
        tag = "单边上涨"
    elif rel_end <= rel_lo + 0.1 and rel_lo < -0.3:
        tag = "跳水"
    else:
        tag = "其他"
    return {
        "tag": tag,
        "high_time": str(bars[hi_i].get("barTime") or "")[11:16],
        "low_time": str(bars[lo_i].get("barTime") or "")[11:16],
        "high_pct": round(rel_hi, 2), "low_pct": round(rel_lo, 2), "close_pct": round(rel_end, 2),
        "bars_n": len(bars),
    }


def _prev_closes(d):
    """当日指数昨收：kline_day.jsonl 里的指数行（没有 preClose 就找前一交易日收盘）"""
    out = {}
    f = MKT / d / "kline_day.jsonl"
    if f.exists():
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            s = o.get("symbol") or ""
            if s in IDX:
                out[s] = o.get("preClose")
    miss = [s for s in IDX if not out.get(s)]
    if miss:
        base = MKT
        prevs = sorted(p.name for p in base.iterdir() if p.is_dir() and p.name[:2] == "20" and p.name < d)
        for p in reversed(prevs):
            g = base / p / "kline_day.jsonl"
            if not g.exists() or not g.stat().st_size:
                continue
            for line in g.open(encoding="utf-8", errors="replace"):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                s = o.get("symbol") or ""
                if s in miss:
                    out[s] = o.get("close")
                    miss.remove(s)
            if not miss:
                break
    return out


def build(days=None):
    days = days or sorted(p.name for p in MKT.iterdir() if p.is_dir() and p.name[:2] == "20")
    out = {}
    for d in days:
        f = MKT / d / "kline_minute.jsonl"
        if not f.exists() or not f.stat().st_size:
            continue
        idx_bars = {s: [] for s in IDX}
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            s = o.get("symbol") or ""
            if s in idx_bars:
                idx_bars[s].append(o)
        pc = _prev_closes(d)
        row = {}
        for s, n in IDX.items():
            bars = sorted(idx_bars[s], key=lambda x: str(x.get("barTime") or ""))
            t = _tag(bars, pc.get(s))
            if t:
                row[n] = t
        if row:
            # 主线用深成；深成缺则上证
            main = row.get("深成") or row.get("上证")
            row["market_tag"] = main.get("tag")
            row["分水岭"] = main.get("high_time") if main.get("tag") == "冲高回落" else (main.get("low_time") if main.get("tag") == "深V" else None)
            out[d] = row
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    return out


def _load():
    if "d" not in _C:
        try:
            _C["d"] = json.loads(OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _C["d"] = {}
    return _C["d"]


def get(D):
    return _load().get(D)


def prev(D):
    ks = sorted(k for k in _load() if k < D)
    return (ks[-1], _load()[ks[-1]]) if ks else (None, None)


def tag(D):
    r = get(D) or {}
    return r.get("market_tag")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", nargs="*")
    a = ap.parse_args()
    out = build(a.days)
    print(f"regime_intraday: {len(out)} 天 → {OUT}")
    for d in sorted(out)[-5:]:
        r = out[d]
        print(f"  {d} {r.get('market_tag')} 分水岭 {r.get('分水岭')} 上证{r.get('上证',{}).get('tag')} 深成{r.get('深成',{}).get('tag')} 创业{r.get('创业板',{}).get('tag')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
