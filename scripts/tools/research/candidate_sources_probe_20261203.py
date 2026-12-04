# -*- coding: utf-8 -*-
"""candidate_sources_probe_20261203.py — 空仓日候选源扩展探针（零 token）。

背景：市况+沉淀映射在 G2 空仓日只能补 3/10，阈值/档位已无效，瓶颈=候选源。
本脚本测 3 个新候选源（互不混合，控制变量）：
  S_A 昨日涨停今日回踩：昨收=涨停价；09:41 涨幅 ∈ [-5%,+2%]；09:41 成交额 > 1亿；按成交额选第 1。
  S_B 龙虎榜 T-1 净买：LHB 最近交易日净买>0；09:41 涨幅 > -3%；按净买额选第 1。
  S_C 竞价强势延续：09:30 开盘涨幅 ∈ [+1%,+5%]；09:41 仍红盘(>0)；按 09:41 成交额选第 1。
入场 09:42 分钟 open；T+1 09:30–09:40:59（-6%/+8%回落2%/截止）。
统计：G2 剩余 7 个空仓日 + 全期（对照参考，不并入主链）。
"""
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import regime_fill_probe_20261203 as RP  # noqa: E402

END = "2026-12-03"
# G2+市况补位后仍空仓的 7 天
EMPTY7 = ["2026-10-26", "2026-10-29", "2026-11-03", "2026-11-06",
          "2026-11-12", "2026-11-13", "2026-11-27"]


def lhb_map(D):
    ds = sorted(p.name for p in (ROOT / "downloads/lhb").glob("20*") if p.name.replace(".", "-") < D)
    if not ds:
        return {}
    try:
        rows = json.loads((ROOT / "downloads/lhb" / ds[-1] / "list.json").read_text(encoding="utf-8")).get("rows") or []
    except (OSError, ValueError):
        return {}
    out = {}
    for r in rows:
        try:
            net = float(r.get("BILLBOARD_NET_AMT") or 0)
            c = str(r.get("SECURITY_CODE") or "")
            if net > 0 and c:
                out[c] = max(out.get(c, 0), net)
        except (TypeError, ValueError):
            continue
    return out


def pick_source(src, D, hist, kd, mn, lhb):
    best = None
    for c, bars in mn.items():
        if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
            continue
        r = kd.get(c)
        if not r:
            continue
        try:
            pc = float(r.get("preClose") or 0)
        except (TypeError, ValueError):
            continue
        if pc <= 0:
            continue
        b41 = bars.get("09:41")
        b42 = bars.get("09:42")
        b30 = bars.get("09:30")
        if not b41 or not b42 or not b30:
            continue
        p41 = float(b41["close"])
        amt41 = float(b41.get("amount") or 0)
        pct41 = (p41 / pc - 1) * 100
        gap = (float(b30["open"]) / pc - 1) * 100
        score = None
        if src == "A":
            hist_rows = [rr for (dd, rr) in hist.get(c, []) if dd < D]
            if not hist_rows:
                continue
            last = hist_rows[-1]
            lu = float(last.get("limitUp") or 0)
            was_lu = lu > 0 and float(last.get("close") or 0) >= lu - 0.005
            if was_lu and -5.0 <= pct41 <= 2.0 and amt41 > 1e8:
                score = amt41
        elif src == "B":
            net = lhb.get(c, 0)
            if net > 0 and pct41 > -3.0:
                score = net
        elif src == "C":
            if 1.0 <= gap <= 5.0 and pct41 > 0 and amt41 > 5e7:
                score = amt41
        if score is not None and (best is None or score > best[0]):
            best = (score, c, float(b42["open"]))
    return best


def main():
    days = RP.day_dirs("2026-09-01", END)
    ds = [d for d in days if "2026-10-26" <= d <= END]
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    pend = []
    done = []
    for D in ds:
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        for t in pend:
            ex = RP.exit_with(mn, t["code"], t["buy"])
            if ex:
                t.update(ex)
                t["pnl"] = (ex["sell"] * (1 - 0.0003) / (t["buy"] * (1 + 0.0003)) - 1) * 100
                done.append(t)
        pend = []
        lhb = lhb_map(D)
        for src in ("A", "B", "C"):
            best = pick_source(src, D, hist, kd, mn, lhb)
            if best:
                sc, c, b = best
                pend.append({"src": src, "D": D, "code": c, "buy": b})
    for src in ("A", "B", "C"):
        ts = [t for t in done if t["src"] == src]
        for label, sub in (("空仓7日", [t for t in ts if t["D"] in EMPTY7]), ("全期", ts)):
            rr = [t["pnl"] for t in sub]
            if rr:
                print(f"{src} {label}: n={len(rr)} 胜{sum(x > 0 for x in rr) / len(rr) * 100:.1f}% "
                      f"均{ST.fmean(rr):+.2f}% 合计{sum(rr):+.1f}% 最差{min(rr):+.1f}%", flush=True)
        for t in ts:
            if t["D"] in EMPTY7:
                print(f"   {t['D']} {t['code']} buy{t['buy']:.2f} sell{t['sell']:.2f} {t['why']} {t['pnl']:+.1f}%", flush=True)


if __name__ == "__main__":
    main()
