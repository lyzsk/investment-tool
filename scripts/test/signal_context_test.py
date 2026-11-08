# -*- coding: utf-8 -*-
"""signal_context_test.py — 断言信号情境包(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/signal_context_test.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "internal"),
                str(ROOT / "scripts" / "services" / "liveline" / "runtime")]
import signal_context as SC  # noqa: E402


def main():
    # 真实样本: 2026-11-06 09:31:33 春光科技 S11, 前收 30.8, 开 32, 涨停 33.88
    D, code, t, px, prev, open_px, up, dn = "2026-11-06", "603657", "09:31:33", 33.88, 30.8, 32.0, 33.88, 27.72
    c = SC.build(D, code, t, px, prev, open_px=open_px, up=up, dn=dn, idx="上证 -0.50% / 创业板 -0.20%",
                 sigma=0.0066, amp30=0.05)
    assert c["time_slot"] == "早盘", c["time_slot"]
    assert abs((c["gap_pct"] or 0) - 3.90) < 0.02, c["gap_pct"]
    assert c["limit_pct"] == 10, c["limit_pct"]
    assert c["theme_role"] in ("主线", "支线", "无题材"), c["theme_role"]
    assert c["theme_role_prev"] in ("主线", "支线", "无题材"), c["theme_role_prev"]
    assert c["theme_phase"] in ("新题材", "发酵", "退潮", "平稳", "无题材"), c["theme_phase"]
    assert c["stock_char"] in ("妖/活跃", "炸板多", "普通", "未知"), c["stock_char"]
    assert c["prev_regime"] in ("冰点", "普跌", "分化", "普涨", None), c["prev_regime"]
    assert c["is_cb"] is False
    assert c["sigma5"] == 0.0066 and c["amp30"] == 0.05
    assert isinstance(c["missing"], list)
    assert "gap" not in c["missing"] and "prev_regime" not in c["missing"], c["missing"]
    # 至少 8 个非 missing 的有值字段
    vals = [k for k, v in c.items() if k != "missing" and v not in (None, "", [])]
    assert len(vals) >= 8, vals

    # 时段边界
    assert SC._slot("09:25:00") == "竞价"
    assert SC._slot("09:30:00") == "早盘"
    assert SC._slot("10:00:00") == "上午"
    assert SC._slot("14:00:00") == "尾盘"
    assert SC._slot("14:57:00") == "尾盘竞价"

    # 转债 + 缺参: 不崩, 显式 missing
    c2 = SC.build("2026-11-06", "111024", "10:30:00", 150.0, None)
    assert c2["is_cb"] is True
    assert "gap" in c2["missing"]
    assert c2["prev_regime"] is not None, "前一日 regime 不该缺"

    # 不存在的票: 不崩
    c3 = SC.build("2026-11-06", "999999", "10:00:00", 1.0, 1.0, open_px=1.0)
    assert c3["theme_role"] == "无题材"
    assert c3["stock_char"] == "未知"

    print("[signal_context_test] OK")
    print(json.dumps(c, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
