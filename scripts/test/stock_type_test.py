# -*- coding: utf-8 -*-
"""stock_type_test.py — 断言票型分类与动态振幅(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/stock_type_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import stock_type as ST  # noqa: E402

CASES = {"002714": "牧原股份", "600977": "中国电影", "600183": "生益科技",
         "002086": "东方海洋", "600261": "阳光照明", "600838": "上海九百",
         "002708": "光洋股份", "603955": "大千生态"}


def main():
    for c, n in CASES.items():
        r = ST.classify(c, "2026-11-06")
        assert r["type"] in ("箱体震荡", "上升趋势", "下降趋势", "短线炒作/高波动", "未知"), r
        assert r["n"] in (5, 10, 30, 60), r
        assert 1 <= r["n_used"] <= 60, r
        assert 0.3 <= r["amp"] <= 20, r
        print(c, n, r)
    # 未知票不崩
    r = ST.classify("999999", "2026-11-06")
    assert r["type"] == "未知"
    print("[stock_type_test] OK")


if __name__ == "__main__":
    main()
