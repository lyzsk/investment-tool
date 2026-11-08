# -*- coding: utf-8 -*-
"""order_fill_match_report.py — 实盘成交 vs 建议单只读匹配报告（2026-11-07；零 token，不写库）

做三件事：
  1. 解析 scripts/dfcf/snapshots/ 的成交 txt（两种格式都认）；
  2. 读 results/decisions/ledger.db 的 trade_order；
  3. 按“同 code + 同方向 + 成交时间在建议后 0~30 分钟 + 价格 ±1%”匹配，输出匹配率/未匹配原因/滑点。
不写 fill、不写 trade_order；只出 docs/review/order_fill_match_20261107.md。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/ontology/order_fill_match_report.py [--from 2026-10-21] [--to 2026-11-05]
"""
import argparse
import datetime as dt
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "results" / "decisions" / "ledger.db"
SNAP = ROOT / "scripts" / "dfcf" / "snapshots"
LINE = re.compile(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s+(\d{6})\s+(\S+)\s+(证券买入|证券卖出|买入|卖出|融券)\s+([\d/]+)\s+([\d.]+)\s+([\d.]+)")


def side_of(s):
    return "BUY" if "买" in s else "SELL"


def parse_file(f):
    day = f.name[:10]
    out = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.match(line)
        if not m:
            continue
        t, code, name, side, qty, px, amt = m.groups()
        if t.count(":") == 1:
            t += ":00"
        q = qty.split("/")[0]
        try:
            out.append({"day": day, "t": t, "code": code, "name": name, "side": side_of(side),
                        "qty": float(q), "px": float(px), "amount": float(amt), "src": f.name})
        except ValueError:
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-10-21")
    ap.add_argument("--to", default="2026-11-05")
    a = ap.parse_args()
    files = sorted(SNAP.glob("20*_成交_*.txt"))
    files = [f for f in files if a.start <= f.name[:10] <= a.to]
    fills = [x for f in files for x in parse_file(f)]
    c = sqlite3.connect(str(DB))
    orders = []
    for row in c.execute("select order_id,decision_id,code,side,px,qty,status,recorded_at from trade_order"):
        os_ = "BUY" if "买" in str(row[3]) else "SELL"
        orders.append({"order_id": row[0], "decision_id": row[1], "code": str(row[2]), "side": os_,
                       "px": row[4], "qty": row[5], "status": row[6], "recorded_at": row[7]})
    c.close()
    matched, unmatched = [], []
    for x in fills:
        try:
            ft = dt.datetime.fromisoformat(f"{x['day']}T{x['t']}")
        except ValueError:
            ft = None
        cands = []
        for o in orders:
            if o["code"] != x["code"] or o["side"] != x["side"] or not o.get("recorded_at"):
                continue
            try:
                ot = dt.datetime.fromisoformat(str(o["recorded_at"]))
            except ValueError:
                continue
            mins = (ft - ot).total_seconds() / 60 if ft else 9999
            if 0 <= mins <= 30 and abs((x["px"] / float(o["px"] or 0) - 1) * 100) <= 1.0:
                cands.append((mins, o))
        if cands:
            cands.sort(key=lambda z: z[0])
            mins, o = cands[0]
            matched.append((x, o, mins, (x["px"] / float(o["px"]) - 1) * 100))
        else:
            reason = "无同 code/方向建议单" if not any(o["code"] == x["code"] and o["side"] == x["side"] for o in orders) else "有单但时间/价格超窗"
            unmatched.append((x, reason))
    L = ["# 实盘成交 vs 建议单匹配报告（只读）", "",
         f"> 范围 {a.start}~{a.to}；成交 {len(fills)} 笔；trade_order {len(orders)} 条。",
         "> 规则：同 code + 同方向 + 成交时间在建议后 0~30 分钟 + 价格 ±1%。不写 fill。", "",
         f"- 匹配 {len(matched)} / {len(fills)} = {len(matched)/len(fills):.0%}" if fills else "- 无成交", "",
         "## 匹配样例", ""]
    for x, o, mins, slip in matched[:20]:
        L.append(f"- {x['day']} {x['t']} {x['name']}({x['code']}) {x['side']} {x['qty']:g}@{x['px']:g} → `{o['order_id']}`（{mins:.0f} 分钟，滑点 {slip:+.2f}%）")
    L += ["", "## 未匹配", ""]
    for x, why in unmatched[:30]:
        L.append(f"- {x['day']} {x['t']} {x['name']}({x['code']}) {x['side']} {x['qty']:g}@{x['px']:g}：{why}")
    L += ["", "## 说明", "",
          "- 当前 trade_order 只覆盖 chain backfill（最晚 10/22）；11/03~11/05 的 live/consult 建议单还没写 trade_order，所以这三天 0 匹配是预期。",
          "- 匹配只认“建议后 0~30 分钟、价格 ±1%”，不是真实成交归属；部分成交、分笔、改单会漏。",
          "- 报告只读，不写 fill；确认规则后再做写入。"]
    out = ROOT / "docs" / "review" / "order_fill_match_20261107.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
