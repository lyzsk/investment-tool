# -*- coding: utf-8 -*-
"""reconcile_fills.py — 交割单 → 机械核销报告(11/4 用户批, 零 token)

为什么: 用户贴交割单后要"立即机械核销"(不等他说想法); 手工对买卖点和当日走势太慢。
本脚本: 解析 snapshots/<日>_成交_*.txt 的成交明细 → 对照当日行情(日线) → 每票给核销结论。
输出: results/review/reconcile_<日>.md
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/trade/dfcf/reconcile_fills.py --date 2026-11-04
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SNAP = ROOT / "scripts" / "dfcf" / "snapshots"
OUT = ROOT / "results" / "review"


def parse_fills(day):
    """交收单成交明细 → [(time, code, name, side, qty, px)]"""
    fs = sorted(SNAP.glob(f"{day}_成交_*.txt"))
    if not fs:
        return []
    fills = []
    for l in fs[-1].read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^(\d{2}:\d{2}:\d{2})\s+(\d{6})\s+(\S+)\s+证券(买入|卖出)\s+(\d+)\s+([\d.]+)", l.strip())
        if m:
            fills.append((m.group(1), m.group(2), m.group(3), "买" if m.group(4) == "买入" else "卖",
                          int(m.group(5)), float(m.group(6))))
    return fills


def day_bars(day):
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not f.exists():
        return {}
    out = {}
    for l in f.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        s = str(r.get("symbol") or "")
        if s[2:4] in ("00", "30", "60", "68") or s.startswith(("sh11", "sz12")):
            out[s[2:]] = r
    return out


def judge(buy_px, sell_px, bar):
    """按当日行情判断买卖点质量"""
    if not bar:
        return "无当日行情"
    lo, hi, cl, pc = float(bar["low"]), float(bar["high"]), float(bar["close"]), float(bar.get("preClose") or 0)
    out = []
    if buy_px:
        if lo and abs(buy_px - lo) / lo < 0.01:
            out.append("买在日内最低区(低吸好)")
        elif hi and (hi - buy_px) / buy_px > 0.05:
            out.append(f"买后日内最高 {(hi/buy_px-1)*100:+.1f}%")
        else:
            out.append(f"买点距最低 {(buy_px/lo-1)*100:+.1f}%、距最高 {(buy_px/hi-1)*100:+.1f}%")
    if sell_px:
        if hi and abs(sell_px - hi) / hi < 0.02:
            out.append("卖在日内最高区(卖得好)")
        elif cl and sell_px < cl:
            out.append(f"卖飞: 收盘 {cl} 比卖价高 {(cl/sell_px-1)*100:+.1f}%")
        else:
            out.append(f"卖点距最高 {(sell_px/hi-1)*100:+.1f}%")
    return "; ".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    fills = parse_fills(a.date)
    if not fills:
        print(f"{a.date}: 没有交割单或无成交明细")
        return 1
    bars = day_bars(a.date)
    by = defaultdict(lambda: {"buy": [], "sell": []})
    for t, c, n, side, q, px in fills:
        by[(c, n)][("buy" if side == "买" else "sell")].append((t, q, px))
    L = [f"# {a.date} 交割单核销(机械)", "", f"成交 {len(fills)} 笔, {len(by)} 只票", ""]
    L.append("| 票 | 买(时间@价) | 卖(时间@价) | 当日走势 | 核销 |")
    L.append("|---|---|---|---|---|")
    total = 0.0
    for (c, n), v in sorted(by.items()):
        bar = bars.get(c) or {}
        buys = v["buy"]
        sells = v["sell"]
        b_txt = " / ".join(f"{t[:5]}@{px}" for t, q, px in buys) or "-"
        s_txt = " / ".join(f"{t[:5]}@{px}" for t, q, px in sells) or "-"
        w_txt = "-"
        if bar:
            pct = (float(bar["close"]) / float(bar["preClose"]) - 1) * 100 if bar.get("preClose") else 0
            w_txt = f"开{bar['open']} 高{bar['high']} 低{bar['low']} 收{bar['close']}({pct:+.2f}%)"
        avg_b = sum(q * px for t, q, px in buys) / sum(q for t, q, px in buys) if buys else None
        avg_s = sum(q * px for t, q, px in sells) / sum(q for t, q, px in sells) if sells else None
        j = judge(avg_b, avg_s, bar)
        if avg_b and avg_s:
            q = min(sum(q for t, q, px in buys), sum(q for t, q, px in sells))
            pnl = (avg_s - avg_b) * q
            total += pnl
            j += f"; 当日配对盈亏 {pnl:+.0f}"
        L.append(f"| {n}({c}) | {b_txt} | {s_txt} | {w_txt} | {j} |")
    L.append("")
    L.append(f"**当日配对盈亏合计: {total:+.0f}**(未配对持仓不计)")
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"reconcile_{a.date}.md"
    f.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {f}")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    main()
