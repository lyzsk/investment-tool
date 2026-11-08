# -*- coding: utf-8 -*-
"""signals_s21_test.py — S21 断板深水 触发断言(零 token)

用中利集团真实数据：
  07-29 前日 2 板、竞价 -3.26%、盘中最低 -7.42% → 应触发
  11-06 前日 2 板、竞价 -1.37%、盘中最低 -5.82% → 不应触发（未破 -6%）
  重复调用 → 只报一次
跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/signals_s21_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import signals as SG  # noqa: E402


class FakeS:
    pass


def make(prev_board, prev, up, open_px):
    s = FakeS()
    s.m = {"prev_board": prev_board, "prev": prev, "up": up, "name": "中利集团"}
    s.open_px = open_px
    s.auc_px = None
    s.open = open_px
    s.s21_done = False
    return s


def main():
    det = object.__new__(SG.Detector)
    det._ev = lambda S, c, t, sig, px, detail, out: out.append({"sig": sig, "px": px, "detail": detail})

    # 07-29: 应触发
    s = make(2, 3.37, 3.71, 3.26)
    out = []
    det._s21(s, ("002309", "09:35:00", 0, 3.12, 0, 0, None, None), out)
    assert len(out) == 1 and out[0]["sig"] == "S21", out
    assert "前日 2 板" in out[0]["detail"] and "-7.42%" in out[0]["detail"], out[0]["detail"]
    print("[signals_s21_test] 07-29 触发 OK:", out[0]["detail"])

    # 11-06: 不应触发（-5.82% 未破 -6%）
    s = make(2, 2.92, 3.21, 2.88)
    out = []
    det._s21(s, ("002309", "10:00:00", 0, 2.75, 0, 0, None, None), out)
    assert len(out) == 0, out
    print("[signals_s21_test] 11-06 不触发 OK（-5.82% 未破 -6%）")

    # 重复调用只报一次
    s = make(2, 3.37, 3.71, 3.26)
    out = []
    det._s21(s, ("002309", "09:35:00", 0, 3.12, 0, 0, None, None), out)
    det._s21(s, ("002309", "09:36:00", 0, 3.10, 0, 0, None, None), out)
    assert len(out) == 1, out
    print("[signals_s21_test] 只报一次 OK")

    # 竞价不在水下 → 不触发
    s = make(2, 3.37, 3.71, 3.40)
    out = []
    det._s21(s, ("002309", "09:35:00", 0, 3.10, 0, 0, None, None), out)
    assert len(out) == 0, out
    print("[signals_s21_test] 竞价水上不触发 OK")

    # 前一日无板 → 不触发
    s = make(0, 3.37, 3.71, 3.26)
    out = []
    det._s21(s, ("002309", "09:35:00", 0, 3.12, 0, 0, None, None), out)
    assert len(out) == 0, out
    print("[signals_s21_test] 前日无板不触发 OK")

    print("[signals_s21_test] OK")


if __name__ == "__main__":
    main()
