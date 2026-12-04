# -*- coding: utf-8 -*-
"""intraday_regime.py — 盘中实时市况（11/9 用户令：regime 要随市场变，不能只等收盘）

数据：downloads/market/<D>/mood.jsonl 最新一行（财联社每分钟：zt/dt/rise/fall/avg）
对比：前 3 个交易日同一文件的收盘值（zt 中位 / avg）
输出：state（冰点/退潮/分化/震荡/修复/发酵/高潮）+ 特征 + as_of 时间

不写任何文件，纯只读；缺数据返回 无数据，不猜。
"""
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"

_CACHE = {"D": None, "t": "", "rows": None}


def _mood_rows(D):
    f = MKT / D / "mood.jsonl"
    if not f.exists():
        return []
    out = []
    try:
        for line in f.open(encoding="utf-8"):
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        return []
    return out


def _prev_days(D, n=3):
    days = sorted(p.parent.name for p in MKT.glob("20*/mood.jsonl"))
    prev = [d for d in days if d < D]
    return prev[-n:]


_LEVELS = [(90, "高潮"), (70, "发酵"), (50, "修复"), (30, "震荡"), (15, "退潮"), (-1, "冰点")]


def _level(zt):
    """涨停家数绝对值分层；不用中位/分位，避免长周期钝化"""
    for lo, name in _LEVELS:
        if zt > lo:
            return name
    return "冰点"


def current(D, at=None):
    """→ {state, zt, base_zt, diff, trend, direction, dt, rise, fall, avg, ratio, at, source}
    分层：涨停家数绝对值（<15 冰点 / 15~30 退潮 / 30~50 震荡 / 50~70 修复 / 70~90 发酵 / >90 高潮）
    基准：前 3 日加权（0.2×T-3 + 0.3×T-2 + 0.5×T-1），越近权重越高
    方向：T-1 vs T-2 的升降；trend：当日 vs 加权基准的偏离
    """
    rows = _mood_rows(D)
    if at:
        rows = [r for r in rows if str(r.get("t") or "")[:8] <= str(at)[:8]]
    if not rows:
        return {"state": "无数据", "source": "mood.jsonl"}
    cur = rows[-1]
    zt, dt_ = float(cur.get("zt") or 0), float(cur.get("dt") or 0)
    rise, fall = float(cur.get("rise") or 0), float(cur.get("fall") or 0)
    avg = float(cur.get("avg") or 0)
    ratio = rise / max(1.0, rise + fall)

    prev_zt, prev_avg = [], None
    for d in _prev_days(D, 3):   # 升序 [T-3, T-2, T-1]
        rs = _mood_rows(d)
        if rs:
            prev_zt.append(float(rs[-1].get("zt") or 0))
            if prev_avg is None:
                prev_avg = float(rs[-1].get("avg") or 0)
    prev_zt = list(reversed(prev_zt))   # 11/9 修正: 改为 [T-1, T-2, T-3], 最近的在前
    # 时间衰减：prev_zt[0]=T-1(0.5), [1]=T-2(0.3), [2]=T-3(0.2)
    w = [0.5, 0.3, 0.2][:len(prev_zt)]
    base_zt = round(sum(x * y for x, y in zip(prev_zt, w)) / sum(w), 1) if prev_zt else zt
    diff = round(zt - base_zt, 1)
    trend = "升温" if diff > 20 else "降温" if diff < -20 else "维持"

    direction = "平稳"
    if len(prev_zt) >= 2:
        direction = "升温" if prev_zt[0] > prev_zt[1] else "降温" if prev_zt[0] < prev_zt[1] else "平稳"

    return {
        "state": _level(zt), "zt": zt, "base_zt": base_zt, "diff": diff,
        "trend": trend, "direction": direction,
        "dt": dt_, "rise": rise, "fall": fall, "avg": round(avg, 3), "ratio": round(ratio, 4),
        "prev_zt": prev_zt, "prev_avg": prev_avg, "at": cur.get("t"), "source": "mood.jsonl",
    }


def flip_green(D, at=None):
    """翻绿预警：返回 (是否翻绿, 详情)
    翻绿 = 上证/深成/创业板任一从红转绿；用 index_snap.jsonl 的最新两条判断。
    缺数据返回 (None, {})，不猜。
    """
    f = MKT / D / "index_snap.jsonl"
    if not f.exists():
        return None, {}
    last = {}
    try:
        for line in f.open(encoding="utf-8"):
            try:
                j = json.loads(line)
            except ValueError:
                continue
            s = j.get("s")
            if s in ("sh000001", "sz399001", "sz399006") and j.get("p") and j.get("pc"):
                last.setdefault(s, []).append((j.get("t"), (j["p"] / j["pc"] - 1) * 100))
    except OSError:
        return None, {}
    out = {}
    for s, arr in last.items():
        arr.sort(key=lambda x: str(x[0]))
        if at:
            arr = [x for x in arr if str(x[0])[:8] <= str(at)[:8]]
        if len(arr) < 2:
            continue
        t0, p0 = arr[-2]
        t1, p1 = arr[-1]
        out[s] = {"t": t1, "now": round(p1, 2), "prev": round(p0, 2),
                  "flip": p0 > 0 and p1 < 0}
    flipped = [s for s, v in out.items() if v.get("flip")]
    return (bool(flipped), out)
