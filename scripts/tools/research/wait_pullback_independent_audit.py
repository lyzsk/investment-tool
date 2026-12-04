# -*- coding: utf-8 -*-
"""等回踩独立逐卡审计：不是 P1 setup-still-valid 回测，只检验原始 B 到价成交后的 T+1 结果。
修复 12/02 前版 A/B/C 完全相同的结构问题；不做全仓链，避免每天只取一笔掩盖分布。
"""
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_granularity_replay as R  # noqa: E402

STOP = 6.0
PULL = min(2.0, 0.4 * STOP)


def wait_events(d):
    R.S.load_stance(d)
    out = []
    for l in (R.LIVE / d / "signals.jsonl").open(encoding="utf-8"):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        c = str(e.get("code") or "")
        if (e.get("grade") or {}).get("action") != "buy" or e.get("shadow_rule"):
            continue
        if len(c) != 6 or c[:2] in ("11", "12") or c in R.S._ambiguous_local_codes(d) or not e.get("t"):
            continue
        try:
            if not R.S.odds_gate(e) or R.S._card_state(e, R.S.cat_of(e)[1]) != "等回踩":
                continue
        except Exception:
            continue
        e["available_t"] = R.add_seconds(e["t"], R.VISIBLE_LAG_S)
        out.append(e)
    return out


def fill(d, e):
    target = float(e["px"]) * (1 - PULL / 100)
    bars = R.mn(d).get(R.sym(e["code"])) or {}
    minute = e["available_t"][:5]
    for t in sorted(bars):
        if t <= minute:  # 下一分钟才挂限价，避免使用信号前同分钟低点。
            continue
        b = bars[t]
        try:
            lo = float(b.get("low") or b.get("close") or 0)
            op = float(b.get("open") or b.get("close") or 0)
        except (TypeError, ValueError):
            continue
        if lo and lo <= target:
            return {"buy_px": min(op, target) if op else target, "buy_bar": t}
    return None


def stat(rows):
    rets = [r["ret_net"] for r in rows]
    if not rets:
        return "n0"
    s = sorted(rets)
    return (f"n{len(s)} 胜{sum(x > 0 for x in s)/len(s)*100:.0f}% 均{statistics.fmean(s):+.2f}% "
            f"中位{statistics.median(s):+.2f}% P10{s[max(0,int(len(s)*.1))]:+.2f}% "
            f"最差{s[0]:+.2f}% 最好{s[-1]:+.2f}%")


def main():
    R.S.load_yaml()
    ds = R.days("2026-10-26", "2026-12-02")
    nxt = {d: ds[i + 1] if i + 1 < len(ds) else None for i, d in enumerate(ds)}
    cards, fills = [], []
    for d in ds:
        for e in wait_events(d):
            cards.append((d, e))
            f = fill(d, e)
            if f:
                fills.append((d, e, f))
    md = ["# 等回踩独立逐卡审计（修正版）", "",
          f"> 卡片 {len(cards)}；下一分钟起 low≤B 才成交 {len(fills)}（{len(fills)/max(1,len(cards))*100:.0f}%）。B=信号价×0.98，-6%止损。",
          "> 本审计不实现 P1 的‘setup仍成立’过滤，因此不能宣称 P1 已完成；它只回答原始等回踩是否有直接执行价值。", ""]
    detail = []
    for cutoff in ("09:40", "09:45", "09:50", "09:55"):
        rows = []
        for d, e, f in fills:
            nd = nxt[d]
            if not nd:
                continue
            pos = {"code": e["code"], "buy_px": f["buy_px"], "sell_end": cutoff}
            try:
                sp = R.sell_position(nd, pos, STOP)
            except RuntimeError:
                continue
            net = (sp["sell_px"] * (1 - R.FEE) / (f["buy_px"] * (1 + R.FEE)) - 1) * 100
            row = {"buy_date": d, "sell_date": nd, "code": e["code"], "name": e.get("name"),
                   "sig": e["sig"], "signal_t": e["t"], "buy_bar": f["buy_bar"], "buy_px": f["buy_px"],
                   "sell_t": sp["sell_t"], "sell_px": sp["sell_px"], "ret_net": net, "why": sp["why"], "cutoff": cutoff}
            rows.append(row)
            detail.append(row)
        md.append(f"- T+1 09:30~{cutoff}：{stat(rows)}")
    md += ["", "## 09:40 截止逐笔", "", "| 买入日 | 卖出日 | 股票 | 信号 | 信号→成交分钟 | 买价 | 卖时 | 卖价 | 净收益% | 卖法 |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in detail:
        if r["cutoff"] != "09:40":
            continue
        md.append(f"| {r['buy_date']} | {r['sell_date']} | {r['name']}({r['code']}) | {r['sig']} | {r['signal_t']}→{r['buy_bar']} | {r['buy_px']:.3f} | {r['sell_t']} | {r['sell_px']:.3f} | {r['ret_net']:+.2f}% | {r['why']} |")
    p = ROOT / "results/live/wait_pullback_independent_20261202.md"
    p.write_text("\n".join(md), encoding="utf-8")
    print(f"cards {len(cards)} fills {len(fills)}")
    print("\n".join(md[:12]))
    print("WROTE", p)


if __name__ == "__main__":
    main()
