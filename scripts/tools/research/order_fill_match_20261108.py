# -*- coding: utf-8 -*-
"""order_fill_match_20261108.py — 交割单 vs 决策账本 trade_order 只读匹配

读 scripts/dfcf/snapshots/<日>_成交_交割单.txt 的成交表，和 results/decisions/ledger.db 的 trade_order 对比：
  同日 + 同代码 + 同方向 → 匹配；交割单有、订单无 → 未匹配；订单有、交割单无 → 未成交。
输出只写股票名 / 笔数 / 匹配率 / 滑点中位；数量金额留在 snapshots，不进 md。
跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/order_fill_match_20261108.py
"""
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SNAP = ROOT / "scripts" / "dfcf" / "snapshots"
LEDGER = ROOT / "results" / "decisions" / "ledger.db"


def parse_fills(path):
    rows, in_fill = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("成交时间"):
            in_fill = True
            continue
        if not in_fill:
            continue
        parts = line.split()
        if len(parts) < 7:
            continue
        t, code, name, side, qty, px = parts[:6]
        if not re.match(r"\d{2}:\d{2}:\d{2}", t):
            continue
        try:
            rows.append({"t": t, "code": code, "name": name,
                         "side": "买" if "买入" in side else "卖", "qty": float(qty), "px": float(px)})
        except ValueError:
            continue
    return rows


def main():
    days = []
    for f in sorted(SNAP.glob("*_成交_交割单.txt")):
        m = re.match(r"(\d{4}-\d{2}-\d{2})_", f.name)
        if m and m.group(1) >= "2026-11-01":
            days.append((m.group(1), f))
    c = sqlite3.connect(str(LEDGER))
    print("日期        成交笔数  订单数  匹配  未匹配  订单未成交  滑点中位")
    for day, f in days:
        fills = parse_fills(f)
        orders = c.execute(
            "select code, side, px, qty from trade_order where recorded_at like ? and side in ('买','卖')",
            (day + "%",)).fetchall()
        used = set()
        matched, unmatched, slip = 0, [], []
        for fl in fills:
            hit = None
            for i, (code, side, opx, qty) in enumerate(orders):
                if i in used:
                    continue
                if str(code) == fl["code"] and side == fl["side"]:
                    hit = (i, opx)
                    break
            if hit:
                used.add(hit[0])
                matched += 1
                if hit[1]:
                    slip.append((fl["px"] / float(hit[1]) - 1) * 100)
            else:
                unmatched.append(fl["name"])
        not_filled = [str(o[0]) for i, o in enumerate(orders) if i not in used]
        slip_med = sorted(slip)[len(slip) // 2] if slip else None
        print("%-11s %6d %7d %6d %7d %10d  %s" % (
            day, len(fills), len(orders), matched, len(unmatched), len(not_filled),
            ("%.2f%%" % slip_med) if slip_med is not None else "-"))
        if unmatched:
            print("   未匹配:", " ".join(unmatched[:12]))
        if not_filled:
            print("   订单未成交:", " ".join(not_filled[:12]))


if __name__ == "__main__":
    main()
