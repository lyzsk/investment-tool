# -*- coding: utf-8 -*-
"""sentiment_stage.py — 情绪阶段闸（T-1 收盘 md + 实时宽度 ctx；零 token）

阶段口径（12/03 搜到的 A 股情绪周期 + 回归）：
  冰点: 涨停<=30 且 跌停>=20 且 最高板<=3        -> 允许低吸
  高潮: 涨停>=80 且 封板率>=70 且 最高板>=5       -> 不买/减仓
  退潮: (跌停>涨停 或 封板率<=55) 且 涨停<60 且 最高板<=4 -> 不买
  其他: 中性 -> 允许
T-1 的 md 给 zt/zb/dt/seal/maxb；实时 ctx（_mood_ctx）给当前 zt/zb/dt/seal，maxb 沿用 T-1。
"""
import re
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
PAT = re.compile(r"财联社涨停池.*?涨停\s*(\d+)\s*只.*?炸板\s*(\d+).*?跌停\s*(\d+).*?封板率\s*(\d+)%.*?最高\s*(\d+)\s*天\s*(\d+)\s*板")
_CACHE = {}


def md_stats(day):
    if not day:
        return None
    if day in _CACHE:
        return _CACHE[day]
    p = ROOT / "md/2026S4" / f"{day}.md"
    out = None
    if p.exists():
        for l in p.open(encoding="utf-8", errors="replace"):
            m = PAT.search(l)
            if m:
                zt, zb, dt, seal, maxd, maxb = map(int, m.groups())
                out = {"zt": zt, "zb": zb, "dt": dt, "seal": seal, "maxd": maxd, "maxb": maxb}
                break
    _CACHE[day] = out
    return out


def prev_md_day(D):
    ds = sorted(p.stem for p in (ROOT / "md/2026S4").glob("2026-*.md") if p.stem < D)
    return ds[-1] if ds else None


def stage_of(s):
    if not s:
        return "中性"
    try:
        zt, zb, dt = int(s.get("zt") or 0), int(s.get("zb") or 0), int(s.get("dt") or 0)
        seal, maxb = int(s.get("seal") or 0), int(s.get("maxb") or 0)
    except (TypeError, ValueError):
        return "中性"
    if zt <= 30 and dt >= 20 and maxb <= 3:
        return "冰点"
    if zt >= 80 and seal >= 70 and maxb >= 5:
        return "高潮"
    if (dt > zt or seal <= 55) and zt < 60 and maxb <= 4:
        return "退潮"
    return "中性"


def live_stage(ctx, prev_stats):
    if not ctx:
        return "中性"
    s = {"zt": ctx.get("zt"), "zb": ctx.get("zb"), "dt": ctx.get("dt"),
         "seal": ctx.get("seal"), "maxb": (prev_stats or {}).get("maxb")}
    return stage_of(s)
