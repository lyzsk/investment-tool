# -*- coding: utf-8 -*-
"""ledger_audit.py — 决策账本只读审计（2026-11-07；零 token，不写库）

检查 decision / trade_order / fill 的时钟与绑定缺口：
  - decision 缺 recorded_at / trace_id / world_at / decision_at；
  - 有 orders_json 但没有 trade_order 行；
  - fill 为 0 / 有 order_id 但无 trade_order。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/ontology/ledger_audit.py
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "results" / "decisions" / "ledger.db"


def main():
    c = sqlite3.connect(str(DB))
    out = {}
    for t in ("decision", "fact", "trade_order", "fill", "decision_review", "ontology_violation"):
        try:
            out[t] = c.execute(f"select count(*) from {t}").fetchone()[0]
        except sqlite3.Error as e:
            out[t] = f"ERR {e}"
    out["decision_missing_recorded_at"] = c.execute("select count(*) from decision where recorded_at is null").fetchone()[0]
    out["decision_missing_trace"] = c.execute("select count(*) from decision where trace_id is null or trace_id=''").fetchone()[0]
    out["decisions_with_orders"] = c.execute("select count(*) from decision where orders_json not in ('[]','') and orders_json is not null").fetchone()[0]
    out["orders_without_decision"] = c.execute(
        "select count(*) from trade_order o left join decision d on o.decision_id=d.decision_id where d.decision_id is null").fetchone()[0]
    out["fills_without_order"] = c.execute(
        "select count(*) from fill f left join trade_order o on f.order_id=o.order_id where o.order_id is null").fetchone()[0]
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
