# -*- coding: utf-8 -*-
"""opponent_model_test.py — 断言对手盘机械位/触及顺序/形态分类(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/opponent_model_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "internal"),
                str(ROOT / "scripts" / "engine" / "decide")]
import opponent_model as OM  # noqa: E402
import kline_similarity as KS  # noqa: E402


def bars(prices, t0=9):
    out = []
    for i, p in enumerate(prices):
        out.append(("09:%02d:00" % (30 + i), p, p * 1.001, p * 0.999, p))
    return out


def main():
    entry = 10.0
    # 冲高回落: +2% 先到, -1% 后到
    b1 = bars([10.0, 10.25, 10.1, 10.0, 9.88])
    h1 = OM.hint(b1, entry)
    assert h1["pattern"] == "冲高回落", h1["pattern"]
    assert h1["order"] == "先+2%", h1["order"]
    assert h1["first"]["+2%"] == "09:31:00", h1["first"]
    assert any(x["name"] == "+2%" and abs(x["px"] - 10.2) < 1e-6 for x in h1["levels"])

    # 深V: 先跌 -1.5%, 再涨到 +2%
    b2 = bars([10.0, 9.85, 9.88, 10.1, 10.2])
    h2 = OM.hint(b2, entry)
    assert h2["pattern"] == "深V", h2["pattern"]
    assert h2["order"] == "先-1%", h2["order"]

    # 单边上涨: +2% 到, -1% 不到
    b3 = bars([10.0, 10.05, 10.1, 10.2, 10.3])
    h3 = OM.hint(b3, entry)
    assert h3["pattern"] == "单边上涨", h3["pattern"]
    assert h3["order"] == "只到+2%", h3["order"]

    # 横盘: 都没到
    b4 = bars([10.0, 10.02, 9.99, 10.01, 10.0])
    h4 = OM.hint(b4, entry)
    assert h4["pattern"] == "横盘", h4["pattern"]
    assert h4["order"] == "都没到", h4["order"]

    # 纯相似度: 同形状距离小, 反形状距离大
    tgt = [1.0, 1.02, 1.05, 1.03, 1.08]
    same = [2.0, 2.04, 2.10, 2.06, 2.16]
    opp = [1.0, 0.98, 0.95, 0.97, 0.92]
    d_same = KS.distance(KS.shape_vector(tgt), KS.shape_vector(same))
    d_opp = KS.distance(KS.shape_vector(tgt), KS.shape_vector(opp))
    assert d_same is not None and d_opp is not None
    assert d_same < d_opp, (d_same, d_opp)
    assert KS.path_tags(tgt) == "单边上涨", KS.path_tags(tgt)

    # match 排序
    res = KS.match(tgt, [("opp", opp), ("same", same)], k=2)
    assert res[0][0] == "same", res

    print("[opponent_model_test] OK")
    print("h1:", h1["pattern"], h1["order"], h1["first"])
    print("h2:", h2["pattern"], h2["order"], h2["first"])
    print("dist same/opp:", round(d_same, 3), round(d_opp, 3))


if __name__ == "__main__":
    main()
