# -*- coding: utf-8 -*-
"""signal_grade_test.py — 断言每个信号都有 a/b/c 三档且动作合法(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/signal_grade_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import signal_grade as SG  # noqa: E402

ALL_SIGS = ["S1", "S2", "S3", "S4a_hold", "S4a_dip", "S4b", "S4c", "S4p", "S5", "S6", "S7", "S8", "S9", "S10",
            "S11", "S12", "S13", "S14", "S15", "S16", "S17", "S18", "S19", "S20",
            "D1", "D2", "D3", "D4", "D5", "R1", "W1", "S21"]
ACTIONS = {"buy", "watch", "sell", "avoid", "hold"}


def ctx(**kw):
    base = {"board": 1, "theme_board_prev": 1, "time_slot": "早盘", "gap_pct": 0.5,
            "prev_regime": "分化", "stock_char": "普通", "theme_role": "无题材",
            "market_now": "上证 +0.30% / 创业板 +0.10%", "is_cb": False, "limit_pct": 10}
    base.update(kw)
    return base


def ev(sig, **kw):
    base = {"sig": sig, "detail": "", "sig_name": sig, "t": "10:00:00", "code": "600000", "px": 10.0}
    base.update(kw)
    return base


def main():
    missing = [s for s in ALL_SIGS if s not in SG.SPEC]
    assert not missing, f"缺少分级规则: {missing}"

    # 每个信号都产出合法三档之一 + 动作 + 失效条件
    for s in ALL_SIGS:
        r = SG.grade(ev(s), ctx())
        assert r["grade"] in ("a", "b", "c"), (s, r)
        assert r["action"] in ACTIONS, (s, r["action"])
        assert r["invalid_if"], f"{s} 没有失效条件"
        assert 0 <= r["confidence"] <= 1, (s, r["confidence"])
        assert "prob" in r and "t1" in r, (s, r.keys())

    # S11 好情境 → a
    good = ctx(theme_board_prev=1, time_slot="早盘", gap_pct=0.5, prev_regime="冰点",
               stock_char="妖/活跃", theme_role="无题材")
    r = SG.grade(ev("S11"), good)
    assert r["grade"] == "a" and r["action"] == "buy", r
    assert any("首板" in x for x in r["reasons"]), r["reasons"]
    assert r["t1"] and r["t1"]["n"] == 545, r["t1"]   # L2 已接 t1_exit_S11

    # S11 坏情境 → c
    bad = ctx(theme_board_prev=4, time_slot="尾盘", gap_pct=5.0, prev_regime="普涨",
              stock_char="炸板多", theme_role="主线")
    r = SG.grade(ev("S11"), bad)
    assert r["grade"] == "c" and r["action"] == "avoid", r

    # S16 卖出型: 红市 → a(卖), 绿市 → 不一定 a
    red = ctx(market_now="上证 +0.80%", prev_regime="普涨")
    green = ctx(market_now="上证 -1.20%", prev_regime="冰点")
    assert SG.grade(ev("S16"), red)["action"] == "sell"
    assert SG.grade(ev("S16"), green)["grade"] != "a"

    # 卖出型 c → hold(不卖)
    r = SG.grade(ev("S18"), ctx(market_now="上证 +0.1%", prev_regime="冰点"))
    # S18 红绿都有 1 分, 恒 a; 用 S13 冰点尾盘测 c
    r2 = SG.grade(ev("S13"), ctx(prev_regime="冰点", time_slot="早盘"))
    assert r2["grade"] == "c" and r2["action"] == "hold", r2

    # 条件单按 30 日振幅动态: amp30=5% → 止盈 1.75% / 止损 0.9%; 20cm 不自动放大到 4%
    ep = SG.grade(ev("S11"), ctx(amp30=0.05))["exit_plan"]
    assert ep["take_profit_pct"] == 1.5 and ep["stop_loss_pct"] == 2.0, ep
    ep8 = SG.grade(ev("S11"), ctx(amp30=0.08))["exit_plan"]
    assert ep8["take_profit_pct"] == 2.0 and ep8["stop_loss_pct"] == 3.0, ep8
    ep20 = SG.grade(ev("S11"), ctx(limit_pct=20, amp30=0.05))["exit_plan"]
    assert ep20["take_profit_pct"] == 1.5, ep20        # 按振幅, 不按 20cm 放大
    assert ep20["by_limit"]["take_profit_pct"] == 4.0, ep20  # 对照版本仍给比例口径

    # 未注册信号 → 默认观察
    r = SG.grade(ev("X9"), ctx())
    assert r["grade"] == "b" and r["action"] == "watch"

    print("[signal_grade_test] OK  signals=%d" % len(ALL_SIGS))


if __name__ == "__main__":
    main()
