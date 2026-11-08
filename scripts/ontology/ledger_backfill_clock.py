# -*- coding: utf-8 -*-
"""ledger_backfill_clock.py — 决策账本 recorded_at 回填（默认 dry-run；2026-11-07）

只补“记录时钟”：把 decision.recorded_at 为空的行的 recorded_at 写成 decision_at。
不动 decision_at / world_at / action / stance / price / orders_json / outcome_json，
不动 trade_order / fill。目的：让 as-of/replay 能区分“何时发生/何时知道”。
用法：
  scripts/.venv/Scripts/python.exe -X utf8 scripts/ontology/ledger_backfill_clock.py          # 只列
  scripts/.venv/Scripts/python.exe -X utf8 scripts/ontology/ledger_backfill_clock.py --apply  # 真写
"""
import argparse
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "results" / "decisions" / "ledger.db"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    c = sqlite3.connect(str(DB))
    rows = c.execute("select decision_id,decision_at,recorded_at from decision where recorded_at is null order by decision_at limit 10").fetchall()
    n = c.execute("select count(*) from decision where recorded_at is null").fetchone()[0]
    print(json.dumps({"db": str(DB), "missing": n, "sample": rows}, ensure_ascii=False, indent=1))
    if a.apply and n:
        c.execute("update decision set recorded_at=decision_at where recorded_at is null")
        c.commit()
        print(f"updated {c.total_changes}")
    elif not a.apply:
        print("dry-run：加 --apply 才写")
    c.close()


if __name__ == "__main__":
    main()
