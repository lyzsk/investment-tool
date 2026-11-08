# -*- coding: utf-8 -*-
"""engine/decide/route.py — 情境路由 v0（11/7 架构层；零 token）

用户 11/7：不做跨风格辩论；路由按 regime 选风格/导师，选中后跑该 skill 自己的 02→03→04→06。
v0 先用预测账本里已有的 skill06 / consult 命中率排序；regime 条件等特征注册表接上后替换。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import forecast_ledger as FL  # noqa: E402


def route(skills, regime=None, min_n=5):
    """返回 [{skill,n,hit,reason}]；样本不足的 skill 保留原顺序并标 insufficient。"""
    c = FL.db()
    out = []
    try:
        for s in skills:
            rows = c.execute(
                "select count(*),avg(hit) from predictions where source in ('skill06','consult') "
                "and context like ? and hit is not null", (f"skill:{s}%",)).fetchone()
            n, hit = rows[0] or 0, rows[1]
            out.append({"skill": s, "n": n, "hit": hit,
                        "reason": "insufficient" if n < min_n or hit is None else "calibrated"})
    finally:
        c.close()
    known = [x for x in out if x["reason"] == "calibrated"]
    unknown = [x for x in out if x["reason"] != "calibrated"]
    known.sort(key=lambda x: -x["hit"])
    return known + unknown
