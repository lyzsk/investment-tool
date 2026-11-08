# -*- coding: utf-8 -*-
"""rule_parser_test.py — 断言规则索引解析结果(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/rule_parser_test.py
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import rule_parser as RP  # noqa: E402


def main():
    rows = RP.parse_all()
    assert rows, "一条都没解析出来"
    assert len(rows) >= 100, f"总条数太少: {len(rows)}"
    assert len(rows) == len({(r["skill"], r["rule_id"]) for r in rows}), "同一 skill 内 rule_id 重复"

    st = RP.stats(rows)
    assert st["by_skill"].get("taoge-skill", 0) >= 90, st["by_skill"]
    assert st["by_skill"].get("market-skill", 0) >= 4, st["by_skill"]
    assert set(st["by_status"]) <= {"✅", "⏳", "❌"}, st["by_status"]

    filled = sum(1 for r in rows if r["action"] or r["situation"])
    assert filled / len(rows) >= 0.8, f"动作/情境填充率太低: {filled}/{len(rows)}"

    # 已知样本: market M3 / taoge A4
    m3 = next(r for r in rows if r["skill"] == "market-skill" and r["rule_id"] == "M3")
    assert "涨停" in m3["action"] and "分化" in (m3["title"] + m3["action"]), m3
    a4 = next(r for r in rows if r["skill"] == "taoge-skill" and r["rule_id"] == "A4")
    assert a4["situation"] and ("高潮" in a4["situation"] or "高潮" in a4["title"]), a4
    assert a4["status"] == "⏳", a4

    # 写盘 + 回读
    with tempfile.TemporaryDirectory() as td:
        p = RP.write(rows, Path(td) / "rule_index.jsonl")
        back = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert len(back) == len(rows), (len(back), len(rows))
        assert back[0]["skill"] and back[0]["rule_id"] and back[0]["status"]

    print(f"[rule_parser_test] OK  total={len(rows)}  filled={filled}/{len(rows)}")
    print(json.dumps(st, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
