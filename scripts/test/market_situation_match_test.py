# -*- coding: utf-8 -*-
"""market_situation_match_test.py — 断言 market-skill 情境卡 + 倒序检索 top-k（零 token）

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/market_situation_match_test.py
断言:
  ① M1~M4 都有情境卡（season/timing/board/pattern/exclude）
  ② M1 精确情境 top1；T日盘中挑板被标 exclude 且降分
  ③ M3 高位分化/涨停≥100/二板/次日接力 top1
  ④ M4 炸板/收盘买 top1
  ⑤ 青岛食品 6连板跌停 情境没有高置信命中（<0.4）= 这是规则缺口，不是硬套
  ⑥ --date 2026-11-11 能带回 2025-11-11 的题材历史（跨年同月），2024 缺 md 标 data_gap
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
import situation_match as SM  # noqa: E402


def by_id(rows, rid):
    return next((r for r in rows if r["id"] == rid), None)


def main():
    rules = SM.load_rules()
    assert len(rules) == 4, f"应 4 条 M 规则, 实际 {len(rules)}"
    for r in rules:
        card = r.get("card")
        assert card, f"{r['id']} 缺情境卡"
        for k in ("season", "timing", "board", "pattern", "exclude"):
            assert k in card, f"{r['id']} 情境卡缺 {k}"

    # ② M1 精确情境
    out = SM.run({"timing": "T+1开盘", "board": "首板", "pattern": "前一日封死涨停", "market": "任意"}, top=4)
    assert out["rules"][0]["id"] == "M1", out["rules"][0]
    assert out["rules"][0]["score"] >= 0.7, out["rules"][0]
    assert not out["rules"][0]["excluded"], out["rules"][0]

    # ②b M1 的“T日盘中挑板”应被 exclude 且降分
    out = SM.run({"timing": "盘中", "board": "高位", "pattern": "回封前买入"}, top=4)
    m1 = by_id(out["rules"], "M1")
    assert m1 is not None, out["rules"]
    assert "timing" in m1["excluded"], m1
    assert m1["score"] < 0, m1

    # ③ M3
    out = SM.run({"emotion": "高位分化", "market": "涨停≥100家", "board": "二板", "timing": "次日接力"}, top=4)
    assert out["rules"][0]["id"] == "M3", out["rules"][0]
    assert out["rules"][0]["score"] >= 0.5, out["rules"][0]

    # ④ M4
    out = SM.run({"board": "炸板", "timing": "收盘买", "pattern": "盘中摸涨停未封"}, top=4)
    assert out["rules"][0]["id"] == "M4", out["rules"][0]
    assert out["rules"][0]["score"] >= 0.6, out["rules"][0]

    # ⑤ 青岛食品 6连板跌停：现有 M 规则没有高置信命中（缺口要单独立规则）
    out = SM.run({"pattern": "6连板后跌停", "timing": "盘中", "board": "高位"}, top=4)
    assert out["rules"][0]["score"] < 0.4, out["rules"][0]

    # ⑥ 跨年同月历史：2025-11-11 题材，2024 缺归档
    out = SM.run({"timing": "T+1开盘", "board": "首板"}, date_str="2026-11-11", top=1)
    assert out["query"]["season"] == "11月", out["query"]
    assert out["history"], "没有带回去年同月历史"
    h = out["history"][0]
    assert h["date"] == "2025-11-11", h
    names = {t["name"] for t in h["themes"]}
    assert "光伏" in names and "机器人概念" in names, names
    assert any("2024-11" in g for g in out["data_gaps"]), out["data_gaps"]

    # ⑦ season 是一等维度：season=11月 时 4 条都命中 season，且不被 as-of 过滤
    out = SM.run({"season": "11月"}, top=4)
    assert len(out["rules"]) == 4, out["rules"]
    assert all("season" in r["matched"] for r in out["rules"]), out["rules"]

    # ⑧ 情境维度可扩展：catalyst=Q3财报 / mystic=字辈；历史同月 md 能搜到“三季报”
    out = SM.run({"catalyst": "Q3财报"}, date_str="2026-11-11", top=4)
    assert all("catalyst" in r["matched"] for r in out["rules"]), out["rules"]
    hits = [h for y in out["history"] for h in (y.get("keyword_hits") or [])]
    assert any(h["match"] == "三季报" for h in hits), hits
    out = SM.run({"mystic": "字辈"}, top=4)
    assert all("mystic" in r["matched"] for r in out["rules"]), out["rules"]

    print("[market_situation_match_test] OK")
    print("  M1 exact top1 / M1 盘中挑板 excluded / M3 top1 / M4 top1 / 青岛 no-match / 2025-11 history / catalyst+玄学可扩展")


if __name__ == "__main__":
    main()
