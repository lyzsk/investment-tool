# -*- coding: utf-8 -*-
"""intraday_quality_gate_20261203.py — 买入卡的"早盘资金质量"约束回测（零 token）。

动因（用户 12/03 复盘）：拓维信息 S3 是纯价格形态信号，09:41 前阴量占比 49.1%
（长飞光纤 38.8%、四川长虹 30.0%）——出货特征没被任何闸识别。
对每个历史买入卡：信号时刻前的分钟阴量占比 = Σamount(close<open) / Σamount。
按占比分组看 T+1 净收益（信号后下一分钟 open 买，T+1 09:30–09:40:59 -6%/+8%回落2%/截止）。
控制变量：全量 vs 阴量占比 ≤40% / ≤45% / ≤50%。
"""
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402

END = "2026-12-03"


def bear_share(mn, c, t):
    bars = mn.get(R.sym(c)) or {}
    up = dn = 0.0
    for hm, b in bars.items():
        if hm > t[:5]:
            continue
        o, cl = float(b["open"]), float(b["close"])
        amt = float(b.get("amount") or 0)
        if cl >= o:
            up += amt
        else:
            dn += amt
    tot = up + dn
    return dn / tot if tot > 0 else None


def main():
    X.END = END
    X.FIXED_SELL_END = "09:40"
    ds = R.days(X.START, END)
    grouped = {}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        grouped.setdefault(e["D"], []).append(e)
    R._EVENTS.update(grouped)
    R.prepare(ds, END)
    rows = []
    for i, D in enumerate(ds):
        nxt = ds[i + 1] if i + 1 < len(ds) else None
        mn_next = R.mn(nxt) if nxt else {}
        for e in R.events(D, END):
            if e["new"] != 0:
                continue
            f, why = R.next_fill(D, e)
            if not f:
                continue
            bs = bear_share(R.mn(D), e["code"], e["t"])
            if bs is None:
                continue
            b = f["buy_px"]
            if nxt:
                ex = RP.exit_with(mn_next, R.sym(e["code"]), b)
            else:
                ex = None
            if not ex:
                continue
            pnl = (ex["sell"] * (1 - 0.0003) / (b * (1 + 0.0003)) - 1) * 100
            rows.append({"D": D, "code": e["code"], "name": e["name"], "sig": e["sig"],
                         "t": e["t"], "bs": bs, "pnl": pnl, "why": ex["why"]})
    print("total", len(rows), flush=True)
    bins = [(0, 0.35), (0.35, 0.40), (0.40, 0.45), (0.45, 0.50), (0.50, 0.55), (0.55, 1.01)]
    for lo, hi in bins:
        sub = [r for r in rows if lo <= r["bs"] < hi]
        if not sub:
            continue
        rr = [r["pnl"] for r in sub]
        print(f"阴量[{lo:.2f},{hi:.2f}): n={len(rr)} 胜{sum(x > 0 for x in rr) / len(rr) * 100:.1f}% "
              f"均{ST.fmean(rr):+.2f}% 中位{ST.median(rr):+.2f}% 最差{min(rr):+.1f}% 最好{max(rr):+.1f}%", flush=True)
    for th in (0.40, 0.45, 0.50):
        sub = [r for r in rows if r["bs"] <= th]
        rr = [r["pnl"] for r in sub]
        cut = [r for r in rows if r["bs"] > th]
        cr = [r["pnl"] for r in cut]
        print(f"≤{th:.0%}: n={len(rr)} 胜{sum(x > 0 for x in rr) / len(rr) * 100:.1f}% 均{ST.fmean(rr):+.2f}% | "
              f"被拦 n={len(cr)} 胜{sum(x > 0 for x in cr) / len(cr) * 100:.1f}% 均{ST.fmean(cr):+.2f}%", flush=True)
    (ROOT / "results/live/intraday_quality_gate_20261203.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("WROTE results/live/intraday_quality_gate_20261203.json", flush=True)


if __name__ == "__main__":
    main()
