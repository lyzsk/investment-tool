# -*- coding: utf-8 -*-
"""review_mentions_pool_test.py — 断言“复盘提到 → 采集池”的提取/分档/幂等（零 token）

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/review_mentions_pool_test.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "md"))
sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
import review_mentions_pool as R  # noqa: E402
import collect_book as C  # noqa: E402


def main():
    # ① 提取: 全名/转债/别名; 题材词和 ETF 不能混进来
    text = ("今天芒果超媒应该竞价，文投控股再B一笔，福新转债才是机器人龙头；"
            "新易盛、东山精密是CPO；盛通能源没敢买；九牧王/澳洋健康玄学低吸；"
            "机器人、食品、能源这些题材词不是票。")
    hits = R.extract(text)
    codes = set(hits)
    for c in ("300413", "600715", "111012", "300502", "002384", "001331", "601566", "002172"):
        assert c in codes, (c, hits)
    assert "159151" not in codes and "159526" not in codes and "159945" not in codes, hits
    assert "300024" not in codes, hits   # “机器人”是题材词，不能当机器人(300024)

    # ② 分档: 复盘提到=review; 手动=manual; watch_seed=seed; 互不污染
    pool = """600000  # 手动
# >>> 复盘提到自动(2026-11-11)
300413  # 芒果超媒
600715  # 文投控股
# <<< 复盘提到自动
# >>> watch_seed 自动(watch_seed.py 生成)
605488
# <<< watch_seed 自动
"""
    g = C.extra_groups(pool)
    assert g["review"] == {"300413", "600715"}, g
    assert g["manual"] == {"600000"}, g
    assert g["seed"] == {"605488"}, g
    act, exp = C.extra_split(pool, "2026-11-11")
    assert {"300413", "600715"} <= act, act
    # 复盘提到不覆盖手动: 手动段只认 g["manual"]
    manual_only = (g["manual"] & act) - g["seed"]
    assert manual_only == {"600000"}, manual_only

    # ③ 写区块幂等: 重复写只保留一个区块, 代码不丢
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "pool.txt"
        p.write_text("600000  # 手动\n# >>> watch_seed 自动\n605488\n# <<< watch_seed 自动\n", encoding="utf-8")
        R.write_section(p, {"300413": "芒果超媒", "600715": "文投控股"}, "2026-11-11")
        R.write_section(p, {"300413": "芒果超媒", "600715": "文投控股", "002278": "神开股份"}, "2026-11-11")
        t = p.read_text(encoding="utf-8")
        assert t.count(R.MARK_B) == 1 and t.count(R.MARK_E) == 1, t
        for c in ("300413", "600715", "002278"):
            assert c in t, t
        assert "605488" in t and "600000" in t, t

    print("[review_mentions_pool_test] OK  extract/分档/幂等")


if __name__ == "__main__":
    main()
