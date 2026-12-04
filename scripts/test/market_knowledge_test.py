# -*- coding: utf-8 -*-
"""market_knowledge_test.py — 断言 market-skill 统一语义层（零 token）

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/market_knowledge_test.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
import market_knowledge as MK  # noqa: E402


def main():
    rows = MK.load(force=True)
    ids = {r["id"] for r in rows}
    assert len(rows) >= 90, len(rows)
    assert {"M1", "M2", "M3", "M4"} <= ids, sorted(ids)[:20]
    assert any(x.startswith("KD") for x in ids) and any(x.startswith("KS") for x in ids)
    assert any(x.startswith("U") for x in ids)

    # M 规则必须带情境卡；U7 的 n=2115 必须能解析出来
    m1 = next(r for r in rows if r["id"] == "M1")
    assert m1["situation"] and "board" in m1["situation"], m1["situation"]
    u7 = next(r for r in rows if r["id"] == "U7")
    assert (u7.get("evidence") or {}).get("n") == 2115, u7.get("evidence")

    # M3: 涨停≥100家 + 高位分化 + 二板 + 次日接力
    m3 = MK.match({"market": "涨停≥100家", "emotion": "高位分化", "board": "二板",
                   "timing": "次日接力", "pattern": "涨停家数高位"}, top=3, families=("M",))
    assert m3 and m3[0]["id"] == "M3", [(r["id"], r["score"]) for r in m3]

    # M4: 炸板 + 收盘买（pattern 要能映射到“盘中摸涨停未封”）
    m4 = MK.match({"board": "炸板", "timing": "收盘买", "pattern": "炸板"}, top=3, families=("M",))
    assert any(r["id"] == "M4" for r in m4), [(r["id"], r["score"]) for r in m4]

    # 无匹配必须明确说“没命中”，不能硬套
    b = MK.brief({"text": "完全无关的天气文本"})
    assert b and "无匹配" in b[0], b

    out, st = MK.build()
    assert out.exists() and out.stat().st_size > 0
    n = sum(1 for l in out.read_text(encoding="utf-8").splitlines() if l.strip())
    assert n == st["total"] == len(rows), (n, st["total"], len(rows))
    print("[market_knowledge_test] OK", json.dumps(st, ensure_ascii=False))


if __name__ == "__main__":
    main()
