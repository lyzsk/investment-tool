# -*- coding: utf-8 -*-
"""support.py — 小样本情境统计的“证据强度”工具（2026-11-03）

替代固定 n<20：
- Beta-Binomial 向父情境收缩（不因样本少就删，也不把 3 单当规律）
- Wilson / 后验区间
- 有效样本量 ESS（按时间衰减、相似度权重）
- 只有区间下界高于基线，才叫“有 edge”；否则只登记“证据不足”
"""
from __future__ import annotations

import math


def wilson(k, n, z=1.96):
    if n <= 0:
        return None
    p = k / n
    den = 1 + z * z / n
    center = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [max(0.0, center - half), min(1.0, center + half)]


def ess(weights):
    """Kish effective sample size."""
    w = [max(0.0, float(x)) for x in weights]
    s1, s2 = sum(w), sum(x * x for x in w)
    return (s1 * s1 / s2) if s2 > 0 else 0.0


def beta_post(k, n, a0=1.0, b0=1.0):
    """Beta-Binomial 后验均值与 95% 区间（等尾近似，避免引入 scipy）。"""
    a, b = a0 + k, b0 + max(0, n - k)
    mean = a / (a + b)
    # 用正态近似给区间；小样本时宁可偏宽，不冒充精确
    sd = math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))
    return {"mean": mean, "lo": max(0.0, mean - 1.96 * sd), "hi": min(1.0, mean + 1.96 * sd),
            "a": a, "b": b}


def summarize(rows, hit_key, weight_key=None, parent=None, half_life_days=60, day_key="date", asof=None):
    """rows: list[dict]；hit_key: bool/int；parent=(hits,n) 父情境先验。
    weight_key: 可选，按时间衰减；返回 n/ESS/rate/区间/是否高于基线。"""
    import datetime as dt
    asof_d = dt.date.fromisoformat(asof) if asof else None
    hits = 0
    ws = []
    for r in rows:
        v = r.get(hit_key)
        if v is None:
            continue
        hits += int(bool(v))
        w = 1.0
        if weight_key:
            w *= max(0.0, float(r.get(weight_key) or 0))
        if asof_d and r.get(day_key):
            try:
                age = max(0, (asof_d - dt.date.fromisoformat(str(r[day_key])[:10])).days)
                w *= 0.5 ** (age / half_life_days)
            except ValueError:
                pass
        ws.append(w)
    n = len(ws)
    if not n:
        return {"n": 0, "ess": 0.0, "rate": None, "wilson": None, "beta": None}
    # 父先验按比例折成弱先验，避免小样本直接归零
    if parent and parent[1] > 0:
        pr = parent[0] / parent[1]
        a0, b0 = 1.0 + 4.0 * pr, 1.0 + 4.0 * (1 - pr)
    else:
        a0, b0 = 1.0, 1.0
    post = beta_post(hits, n, a0, b0)
    return {"n": n, "hits": hits, "ess": round(ess(ws), 2), "rate": round(hits / n, 4),
            "wilson": [round(x, 4) for x in wilson(hits, n)] if wilson(hits, n) else None,
            "beta": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in post.items()},
            "edge": (post["lo"] > (parent[0] / parent[1])) if parent and parent[1] > 0 else None}


if __name__ == "__main__":
    print(summarize([{"hit": True}, {"hit": False}, {"hit": True}], "hit"))
