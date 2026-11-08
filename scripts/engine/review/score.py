# -*- coding: utf-8 -*-
"""engine/review/score.py — 预测核销/记分卡入口（11/7 架构层；零 token）"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import forecast_ledger as FL  # noqa: E402


def score(source, kind, context=None):
    c = FL.db()
    try:
        return FL.calib(c, source, kind, context)
    finally:
        c.close()


def summary():
    c = FL.db()
    try:
        n = FL.write_summary(c)
        return {"rows": n, "path": str(ROOT / "results" / "forecast" / "summary.md")}
    finally:
        c.close()
