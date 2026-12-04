# -*- coding: utf-8 -*-
"""board_time_stats_20261203.py — 首板封板时间 × 次日表现（零 token，全市场）。

对 10/26–12/03 每个首板（昨收=涨停 且前一日非涨停，正股）：
  封板时间 = 首板日分钟里第一根 close>=limitUp 的分钟；
  次日表现 = 次日 open% / 09:40% / close%（相对首板日收盘）。
分档：<10:00 早盘板、10:00–11:28 上午板、11:29–11:30 午前偷袭、13:00–13:59 午后直拉、14:00+ 尾盘板。
另分：一字板（首板日 open=low=high=limitUp）/ 换手板 / 烂板（封板后收盘仍涨停但盘中开过）。
"""
import json
import statistics as ST
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import regime_fill_probe_20261203 as RP  # noqa: E402

END = "2026-12-03"


def stat(vals):
    if not vals:
        return "n=0"
    return f"n={len(vals)} 均{ST.fmean(vals):+.2f}% 中位{ST.median(vals):+.2f}% 胜{sum(v > 0 for v in vals) / len(vals) * 100:.0f}%"


def main():
    days = RP.day_dirs("2026-09-01", END)
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    groups = defaultdict(lambda: defaultdict(list))
    for i, D in enumerate(days):
        if D < "2026-10-26" or i + 1 >= len(days):
            continue
        N = days[i + 1]
        kdN = RP.load_day(N)
        mnN = RP.load_minute(N)
        mnD_all = RP.load_minute(D)   # 每天只读一次，避免按票重复读文件
        for c, series in hist.items():
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            prev = [(d, r) for d, r in series if d < N][-2:]
            if len(prev) < 2:
                continue
            (d1, r1), (d2, r2) = prev[0], prev[1]
            if d2 != D:
                continue
            lu1 = float(r2.get("limitUp") or 0)
            lu0 = float(r1.get("limitUp") or 0)
            if not (lu1 > 0 and float(r2.get("close") or 0) >= lu1 - 0.005):
                continue
            if lu0 > 0 and float(r1.get("close") or 0) >= lu0 - 0.005:
                continue
            # 封板时间 & 板型
            mnD = mnD_all.get(c) or {}
            seal_t = None
            opened = False
            for hm in sorted(mnD):
                cl = float(mnD[hm]["close"])
                if cl >= lu1 - 0.005 and seal_t is None:
                    seal_t = hm
                elif seal_t is not None and cl < lu1 - 0.005:
                    opened = True
            o = float(r2.get("open") or 0)
            l = float(r2.get("low") or 0)
            if abs(o - lu1) < 0.005 and abs(l - lu1) < 0.005:
                shape = "一字"
            elif opened:
                shape = "烂板回封"
            else:
                shape = "换手"
            if seal_t is None:
                continue
            if seal_t < "10:00":
                slot = "<10:00"
            elif seal_t < "11:29":
                slot = "10-11:28"
            elif seal_t <= "11:30":
                slot = "11:29-11:30"
            elif seal_t < "14:00":
                slot = "13-14:00"
            else:
                slot = ">14:00"
            rn = kdN.get(c) or {}
            pc = float(r2.get("close") or 0)
            if pc <= 0:
                continue
            op = (float(rn.get("open") or 0) / pc - 1) * 100 if rn.get("open") else None
            cl = (float(rn.get("close") or 0) / pc - 1) * 100 if rn.get("close") else None
            b40 = (mnN.get(c) or {}).get("09:40")
            m40 = (float(b40["close"]) / pc - 1) * 100 if b40 else None
            for key in (f"time={slot}", f"shape={shape}", "ALL"):
                if op is not None:
                    groups[key]["open"].append(op)
                if m40 is not None:
                    groups[key]["m40"].append(m40)
                if cl is not None:
                    groups[key]["close"].append(cl)
    for k in sorted(groups):
        g = groups[k]
        print(f"{k}: open {stat(g['open'])} | 09:40 {stat(g['m40'])} | close {stat(g['close'])}", flush=True)


if __name__ == "__main__":
    main()
