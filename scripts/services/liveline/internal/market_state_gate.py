# -*- coding: utf-8 -*-
"""market_state.py — 实时市况状态（零 token；3秒/1分钟可调用）

设计（用户 12/03：市况要时时同步影响信号，不是只针对 09:41）：
- 参照：上证/创业板/国证2000 相对自身分时均价、MA5、5 分钟斜率；可选宽度 rise/fall、zt/zb。
- 动态：均价/MA5/斜率都是滚动的；level 随每分钟更新。
- 预测：斜率与宽度方向作为"接下来强弱"的代理；回测用 T+1 结果核销。
输出：score（约 -1.5~1.5）、level（strong/neutral/weak）、detail。
"""
import json
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
PANEL = ROOT / "downloads" / "market"


def _clip(x, a, b):
    return max(a, min(b, x))


def series_from_panel(p, ks=("SH", "CYB", "GZ2000"), tail=4000):
    """从 panel_minute.jsonl 读各指数 (t,p,pct) 序列；tail 行足够当日。"""
    out = {k: [] for k in ks}
    if not p.exists():
        return out
    with p.open("rb") as fh:
        fh.seek(0, 2)
        n = fh.tell()
        fh.seek(max(0, n - tail * 220))
        data = fh.read().decode("utf-8", "ignore").splitlines()
    for l in data[1:]:
        try:
            r = json.loads(l)
        except ValueError:
            continue
        k = r.get("k")
        if k in out and r.get("t") and r.get("p") is not None:
            out[k].append((str(r["t"])[:8], float(r["p"]), r.get("pct")))
    return out


def state(series, t, ctx=None):
    """series={k:[(t,p,pct)]}；t=HH:MM:SS；ctx 可选 {rise,fall,zt,zb,avg}。"""
    idx = []
    detail = {}
    for k, arr in series.items():
        xs = [(tt, p, pc) for tt, p, pc in arr if tt <= t]
        if len(xs) < 5:
            continue
        ps = [x[1] for x in xs]
        p = ps[-1]
        pct = None
        for tt, pp, pc in reversed(xs):
            if pc is not None:
                pct = float(pc)
                break
        if pct is None:
            pc0 = xs[0][2]
            pct = (p / float(pc0) - 1) * 100 if pc0 else 0.0
        avg = sum(ps) / len(ps)
        ma5 = sum(ps[-5:]) / min(5, len(ps))
        slope5 = (p / ps[-6] - 1) * 100 if len(ps) >= 6 else 0.0
        s = (0.25 * _clip(pct, -2, 2)
             + 0.25 * (1 if p > avg else -1)
             + 0.25 * (1 if p > ma5 else -1)
             + 0.25 * _clip(slope5, -1, 1))
        idx.append(s)
        detail[k] = {"pct": round(pct, 2), "above_avg": p > avg, "above_ma5": p > ma5, "slope5": round(slope5, 2)}
    if not idx:
        return {"score": 0.0, "level": "neutral", "detail": detail}
    score = 0.7 * (sum(idx) / len(idx))
    if ctx:
        try:
            rise, fall = float(ctx.get("rise") or 0), float(ctx.get("fall") or 0)
            zt, zb = float(ctx.get("zt") or 0), float(ctx.get("zb") or 0)
            avg = float(ctx.get("avg") or 0)
            if rise + fall > 0:
                score += 0.2 * (rise / (rise + fall) - 0.5) * 2
            if zt + zb > 0:
                score += 0.1 * (zt / (zt + zb) - 0.5) * 2
            score += 0.05 * _clip(avg, -2, 2)
        except (TypeError, ValueError):
            pass
    level = "strong" if score >= 0.3 else ("weak" if score <= -0.3 else "neutral")
    return {"score": round(score, 3), "level": level, "detail": detail}


def from_panel(day, t=None, ctx=None):
    p = PANEL / day / "panel_minute.jsonl"
    s = series_from_panel(p)
    if t is None:
        ts = [tt for arr in s.values() for tt, _, _ in arr]
        t = max(ts) if ts else "15:00:00"
    return state(s, t, ctx)


if __name__ == "__main__":
    print(from_panel("2026-12-03"))
