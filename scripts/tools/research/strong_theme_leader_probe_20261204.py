# -*- coding: utf-8 -*-
"""strong_theme_leader_probe_20261204.py — 昨日最强题材的高标接力（零 token）。

来源：11/02 文化传媒 37 家涨停（第二名两倍），11/03 文投控股高标接力；11/03、11/04 连续涨停。
规则：T-1 日 theme_life 涨停家数最多的题材（需≥5家）；选题材内板高最高的正股；
T 日 09:41–10:00 涨幅[-3%,+9.5%] 且买入价未封涨停，第一根分钟 open 买；
T+1 09:30–09:40:59 卖。统计全期与 V3 空仓日。
"""
import json
import statistics as ST
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/paperline/tools"))
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402
import theme_life as TLF  # noqa: E402

END = "2026-12-03"
EMPTY = ["2026-10-26", "2026-10-28", "2026-10-29", "2026-11-03", "2026-11-06", "2026-11-12",
         "2026-11-13", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-25", "2026-11-27"]


def main():
    days = RP.day_dirs("2026-09-01", END)
    ds = [d for d in days if "2026-10-26" <= d <= END]
    rows = TLF.rows_canon()
    by_date = {}
    for r in rows:
        by_date.setdefault(r[0], []).append(r)
    out = []
    out_conf = []
    for i, D in enumerate(ds[:-1]):
        N = days[days.index(D) + 1]
        prev = days[days.index(D) - 1]
        rr = [r for r in by_date.get(prev, []) if r[5]]
        cnt = Counter(r[1] for r in rr)
        if not cnt:
            continue
        th, n = cnt.most_common(1)[0]
        if n < 5:
            continue
        cand = [r for r in rr if r[1] == th]
        cand.sort(key=lambda r: (float(r[4] or 0), str(r[3])), reverse=True)
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        mnN = RP.load_minute(N)
        # 当日题材 09:41 as-of 强度：同题材至少2只仍涨停，且成员平均涨幅>0（防昨日主线今日退潮）
        members_today = [r for r in rows if r[1] == th]
        seals, pcts = 0, []
        for m in members_today:
            mc = str(m[3])
            bar = (mn.get(mc) or {}).get("09:41")
            mkd = kd.get(mc) or {}
            pc0 = float(mkd.get("preClose") or 0)
            lu0 = float(mkd.get("limitUp") or 0)
            if not bar or pc0 <= 0:
                continue
            px0 = float(bar["close"])
            pcts.append((px0 / pc0 - 1) * 100)
            seals += bool(lu0 > 0 and px0 >= lu0 - 0.005)
        confirmed = seals >= 2 and pcts and ST.fmean(pcts) > 0
        for r in cand[:3]:
            c = str(r[3])
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            bars = mn.get(c) or {}
            pc = float((kd.get(c) or {}).get("preClose") or 0)
            lu = float((kd.get(c) or {}).get("limitUp") or 0)
            if pc <= 0:
                continue
            for hm in sorted(bars):
                if "09:41" <= hm <= "10:00":
                    b = float(bars[hm]["open"])
                    pct = (float(bars[hm]["close"]) / pc - 1) * 100
                    if -3 <= pct <= 9.5 and not (lu > 0 and b >= lu - 0.005):
                        ex = RP.exit_with(mnN, c, b)
                        if ex:
                            ret = (ex["sell"] * (1 - R.FEE) / (b * (1 + R.FEE)) - 1) * 100
                            rec = {"D": D, "theme": th, "theme_n": n, "code": c,
                                   "name": r[2], "board": r[4], "buy": b, "ret": ret, "why": ex["why"]}
                            out.append(rec)
                            if confirmed:
                                out_conf.append(rec)
                        break
    for label, ss in (("全期", out), ("空仓日", [r for r in out if r["D"] in EMPTY]),
                      ("全期+当日题材确认", out_conf), ("空仓日+当日题材确认", [r for r in out_conf if r["D"] in EMPTY])):
        if not ss:
            print(label, "n=0")
            continue
        rr = [r["ret"] for r in ss]
        print(f"{label}: n={len(rr)} 胜{sum(x > 0 for x in rr) / len(rr) * 100:.1f}% "
              f"均{ST.fmean(rr):+.2f}% 中位{ST.median(rr):+.2f}% 最差{min(rr):+.1f}%", flush=True)
    for r in out:
        print(f"{r['D']} {r['theme']}({r['theme_n']}) {r['name']}({r['code']}) 板{r['board']} "
              f"buy{r['buy']:.2f} ret{r['ret']:+.1f}% {r['why']}", flush=True)
    (ROOT / "results/live/strong_theme_leader_probe_20261204.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
