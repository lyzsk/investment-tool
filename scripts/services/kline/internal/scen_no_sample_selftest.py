# -*- coding: utf-8 -*-
"""scen_no_sample_selftest.py — 无同情境样本必须回退中位路径，且不能崩（零 token）

用 603533/2026-11-03 的真实特征，把 typ 改成不可能值 → 硬门槛必然全拒；
断言 _rep 返回 MEDIAN + median_path + no_sample，并带 gate_reasons。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "kline" / "internal"))
import scen_v2 as S  # noqa: E402


def main():
    df = S.feat()
    row = df[(df["symbol"] == "sh603533") & (df["trade_date"] == "2026-11-03")]
    assert not row.empty, "603533 2026-11-03 不在特征表；先 python scen_v2.py build"
    cur = row.iloc[0].copy()
    pool, dist = S._knn_pool("2026-11-03", cur)
    bad = cur.copy()
    bad["typ"] = 99
    rep, st = S._rep(pool, dist, pool["y1"].values == 4, float(cur["close"]), cur=bad)
    assert rep and rep.get("code") == "MEDIAN", rep
    assert st.get("no_sample") is True and st.get("median_path") is True, st
    assert st.get("gate_reasons"), st
    print("scen no_sample selftest OK", {"n": st.get("近邻n"), "reasons": st.get("gate_reasons")[:3]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
