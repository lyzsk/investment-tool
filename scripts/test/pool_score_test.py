# -*- coding: utf-8 -*-
"""pool_score_test.py — 断言池子升降级状态机(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/pool_score_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import pool_score as PS  # noqa: E402


def main():
    q = PS.quality_map("2026-11-06", days=10)
    assert q, "近 10 天没有信号质量数据"
    assert all(-1 <= v["score"] <= 2 for v in q.values()), "质量分越界"
    assert any(v["n"] >= 5 for v in q.values()), "没有样本 ≥5 的票"

    pm = PS.PoolManager()
    pm.reset_day("2026-11-06")
    # 升级: 连续 2 次 high
    assert not pm.update("A", 5, 0)
    assert pm.update("A", 5, 700)          # up=2, 冷却已过
    assert pm.st["A"]["in_pool"]
    # 降级: 连续 3 次低
    assert pm.update("A", 0, 1400)
    assert pm.update("A", 0, 2100)
    assert not pm.update("A", 0, 2800)
    assert not pm.st["A"]["in_pool"]
    # key 票永远在
    assert pm.update("B", -9, 3000, key=True)
    assert pm.st["B"]["in_pool"]
    # 身份票不受降级影响
    assert pm.update("B", -9, 4000, key=True)

    print(f"[pool_score_test] OK  quality={len(q)} 只")


if __name__ == "__main__":
    main()
