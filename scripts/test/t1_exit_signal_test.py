# -*- coding: utf-8 -*-
"""t1_exit_signal_test.py — 断言 T+1 卖出建议(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/t1_exit_signal_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import t1_exit_signal as TE  # noqa: E402


def main():
    assert TE.levels(10.0, 0.03)[0] == 1.5 and TE.levels(10.0, 0.03)[1] == 1.5
    assert TE.levels(10.0, 0.08)[0] == 2.0 and TE.levels(10.0, 0.08)[1] == 3.0

    # 止盈
    r = TE.advise("09:35:00", 10.16, 10.0, 0.05)
    assert r and r["action"] == "sell" and r["kind"] == "止盈", r
    # 止损
    r = TE.advise("09:32:00", 9.79, 10.0, 0.05)
    assert r and r["kind"] == "止损", r
    # 开盘冲高回落
    r = TE.advise("09:40:00", 10.10, 10.0, 0.05, day_high=10.20)
    assert r and r["kind"] == "冲高回落", r
    # 午后反抽
    r = TE.advise("13:20:00", 10.06, 10.0, 0.05, vw=10.02)
    assert r and r["kind"] == "午后反抽", r
    # 尾盘没到止盈
    r = TE.advise("14:35:00", 10.05, 10.0, 0.05)
    assert r and r["kind"] == "尾盘", r
    # 转债 T+0 不走 T+1
    assert TE.advise("09:35:00", 10.2, 10.0, 0.05, is_cb=True) is None
    # 已止盈过不重复
    assert TE.advise("09:35:00", 10.16, 10.0, 0.05, sold_tp=True) is None

    print("[t1_exit_signal_test] OK")


if __name__ == "__main__":
    main()
