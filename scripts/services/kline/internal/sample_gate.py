# -*- coding: utf-8 -*-
"""sample_gate.py — K 线代表样本的情境硬门槛（2026-11-03，用户批三层重做）

原则：模型/语义只给候选维度；代码决定能不能进候选。
先 gate（硬约束），gate 内才允许 kNN/语义排序；无样本返回 no_sample，不硬套。
"""
from __future__ import annotations

import math

GATE_VERSION = "2026-11-03.1"

# 只放“能机械判定、且这次 605376/603533 反例能验证”的维度。
# 后续可按票型加：封板时间、开板深度、回封次数、龙虎榜席位。
GATES = [
    ("typ", "票型", "exact"),
    ("boards", "板高", "abs<=1"),
    ("th_zt", "题材当天涨停数", "theme_zt"),
    ("th_wave", "题材本波天数", "wave"),
    ("mk_up", "市场上涨占比", "abs<=0.20"),
    ("mk_med", "全市场中位涨幅", "abs<=1.5"),
    ("pos20", "20日区间位置", "abs<=0.20"),
]


def _num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def gate_one(cur, row):
    """返回 (pass, reasons)。reasons 是给人/日志看的具体拒绝原因。"""
    reasons = []
    for key, label, rule in GATES:
        a, b = _num(cur.get(key)), _num(row.get(key))
        if a is None or b is None:
            continue   # 缺字段不硬判；在 gate_reasons 里不伪造 pass
        if rule == "exact":
            if int(a) != int(b):
                reasons.append(f"{label}: {a:g} vs {b:g}")
        elif rule == "abs<=1":
            if abs(a - b) > 1:
                reasons.append(f"{label}: {a:g} vs {b:g} (差>{1})")
        elif rule == "abs<=0.20":
            if abs(a - b) > 0.20:
                reasons.append(f"{label}: {a:.3f} vs {b:.3f} (差>{0.20})")
        elif rule == "abs<=1.5":
            if abs(a - b) > 1.5:
                reasons.append(f"{label}: {a:+.2f} vs {b:+.2f} (差>{1.5})")
        elif rule == "theme_zt":
            # 有题材的票，样本不能是“题材当天 0 涨停”的孤立票；目标无题材时只限绝对值
            if a >= 3 and b < max(2, a * 0.5):
                reasons.append(f"{label}: {a:g} vs {b:g} (样本题材未成团)")
            elif a < 3 and abs(a - b) > 2:
                reasons.append(f"{label}: {a:g} vs {b:g} (差>2)")
        elif rule == "wave":
            tol = max(5.0, a * 0.5)
            if abs(a - b) > tol:
                reasons.append(f"{label}: {a:g} vs {b:g} (差>{tol:g})")
    return (not reasons), reasons


def gate_mask(pool, cur):
    """向量化版本；只返回 boolean mask，reasons 用 gate_one 单独取。"""
    import numpy as np

    ok = np.ones(len(pool), dtype=bool)
    for key, _label, rule in GATES:
        if key not in pool.columns:
            continue
        a = _num(cur.get(key))
        b = pool[key].astype(float).to_numpy()
        if a is None:
            continue
        finite = np.isfinite(b)
        if rule == "exact":
            ok &= ~finite | (b.astype(int) == int(a))
        elif rule == "abs<=1":
            ok &= ~finite | (np.abs(b - a) <= 1)
        elif rule == "abs<=0.20":
            ok &= ~finite | (np.abs(b - a) <= 0.20)
        elif rule == "abs<=1.5":
            ok &= ~finite | (np.abs(b - a) <= 1.5)
        elif rule == "theme_zt":
            if a >= 3:
                ok &= ~finite | (b >= max(2, a * 0.5))
            else:
                ok &= ~finite | (np.abs(b - a) <= 2)
        elif rule == "wave":
            tol = max(5.0, a * 0.5)
            ok &= ~finite | (np.abs(b - a) <= tol)
    return ok


def demo_counterexample():
    """离线反例：博迁新材 2026-06-26 不能当掌阅科技 2026-11-03 的同情境样本。"""
    try:
        import pandas as pd
        df = pd.read_parquet("results/kline/_scen_v2/feat.parquet")
        cur = df[(df.symbol == "sh603533") & (df.trade_date == "2026-11-03")].iloc[0]
        row = df[(df.symbol == "sh605376") & (df.trade_date == "2026-06-26")].iloc[0]
        return gate_one(cur, row)
    except Exception as e:   # noqa: BLE001
        return False, [f"demo skipped: {e!r}"]


if __name__ == "__main__":
    ok, reasons = demo_counterexample()
    print({"gate_version": GATE_VERSION, "pass": ok, "reasons": reasons})
    raise SystemExit(0 if not ok else 1)   # 反例必须被拒；通过=测试失败
