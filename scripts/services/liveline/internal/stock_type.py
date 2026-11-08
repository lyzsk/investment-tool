# -*- coding: utf-8 -*-
"""stock_type.py — 票型分类 + 动态振幅(11/8 建, 零 token, 纯只读)

用户 11/8: 固定 30 日振幅一刀切不妥。牧原股份是箱体, 中国电影是 45 度上升箱体,
九阳股份绕异动, 东方海洋短线炒作, 生益科技持续下跌, 上海九百/光洋股份/大千生态各不相同。
先判票型, 再选 n 日和振幅口径:
  箱体震荡    n=60, 振幅=近 60 日 (high-low)/prev 中位(区间高度)
  上升趋势    n=10, 振幅=近 10 日中位(趋势中的回撤)
  下降趋势    n=10, 振幅=近 10 日中位(反弹幅度)
  短线炒作    n=5,  振幅=近 5 日中位(当下波动)
  高波动      n=5
  未知        n=30
分类只用 D 之前日线, 不偷看当天。
"""
import json
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DAILY = ROOT / "downloads" / "quotes" / "daily"
_CACHE = {}


def _bars(code, D, n=60):
    f = DAILY / f"{code}.json"
    if not f.exists():
        return []
    try:
        j = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ks = [x for x in (j.get("klines") or []) if x.get("d") and x.get("c") and x.get("d") < D]
    ks.sort(key=lambda x: x["d"])
    return ks[-n:]


def _slope_pct(ks):
    """近 n 日收盘线性斜率, 换算成 %/日"""
    if len(ks) < 10:
        return None
    y = [float(x["c"]) for x in ks]
    x = list(range(len(y)))
    mx, my = sum(x) / len(x), sum(y) / len(y)
    den = sum((a - mx) ** 2 for a in x)
    if not den or not my:
        return None
    return (sum((a - mx) * (b - my) for a, b in zip(x, y)) / den) / my * 100


def classify(code, D):
    """→ {type, n, amp, slope, amp5, amp20, amp60}"""
    key = (code, D)
    if key in _CACHE:
        return _CACHE[key]
    ks = _bars(code, D, 60)
    if len(ks) < 10:
        out = {"type": "未知", "n": 30, "amp": 3.0, "slope": None, "amp5": None, "amp20": None, "amp60": None}
        _CACHE[key] = out
        return out
    amps = []
    for a, b in zip(ks, ks[1:]):
        try:
            amps.append((float(b["h"]) - float(b["l"])) / float(a["c"]) * 100)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
    if not amps:
        out = {"type": "未知", "n": 30, "amp": 3.0, "slope": None, "amp5": None, "amp20": None, "amp60": None}
        _CACHE[key] = out
        return out
    amp5 = st.median(amps[-5:]) if len(amps) >= 5 else None
    amp20 = st.median(amps[-20:]) if len(amps) >= 20 else None
    amp60 = st.median(amps[-60:])
    slope = _slope_pct(ks)
    # 近 10 日涨跌停/大幅波动次数
    zt = 0
    for a, b in zip(ks[-11:], ks[-10:]):
        try:
            if abs(float(b["c"]) / float(a["c"]) - 1) >= 0.095:
                zt += 1
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            pass
    # 11/8 修正: 趋势优先于"高波动"; 只有波动明显放大(amp20 > 1.3×amp60)或连续涨跌停才算短线
    short = bool((amp20 and amp60 and amp20 > 7 and amp20 > amp60 * 1.3)
                 or zt >= 2 or (amp5 and amp60 and amp5 > amp60 * 1.8))
    if slope is not None and slope < -0.3 and not (amp20 and amp60 and amp20 > amp60 * 1.6):
        typ, n = "下降趋势", 10   # 持续下跌优先; 只有波动明显放大才当短线
    elif slope is not None and slope > 0.5 and zt >= 2:
        typ, n = "短线炒作/高波动", 5
    elif slope is not None and slope > 0.3 and not short:
        typ, n = "上升趋势", 10
    elif short:
        typ, n = "短线炒作/高波动", 5
    elif slope is not None and slope > 0.15:
        typ, n = "上升趋势", 10
    elif slope is not None and slope < -0.15:
        typ, n = "下降趋势", 10
    else:
        typ, n = "箱体震荡", 60
    amp = st.median(amps[-n:]) if len(amps) >= min(n, len(amps)) else amp60
    out = {"type": typ, "n": n, "n_used": min(n, len(amps)), "amp": round(amp, 2),
           "slope": None if slope is None else round(slope, 3),
           "amp5": None if amp5 is None else round(amp5, 2),
           "amp20": None if amp20 is None else round(amp20, 2),
           "amp60": round(amp60, 2)}
    _CACHE[key] = out
    return out


def dynamic_amp(code, D):
    """→ 振幅(小数) + 类型; 给 signal_context/exit_plan 用"""
    c = classify(code, D)
    return {"type": c["type"], "n": c["n"], "amp": round(c["amp"] / 100, 4)}
