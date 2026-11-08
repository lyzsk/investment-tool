# -*- coding: utf-8 -*-
"""t1_exit_live_test.py — 断言 signals.Detector 能产出 T1 卖出事件(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/t1_exit_live_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import signals as SIG  # noqa: E402


def main():
    SIG.D_NOW["D"] = "2026-11-06"
    meta = SIG.Meta("2026-11-06")
    det = SIG.Detector("2026-11-06", meta)
    det.t1 = {"603657": 30.0}   # 假设昨日买入价 30.0
    S = SIG.St(meta.get("603657"))
    S.open = 32.0
    S.day_hi = 33.88
    t, x, p = "09:35:00", SIG.trs("09:35:00"), 33.88
    ctx = ("603657", t, x, p, 0, None, [], [])
    out = []
    det._t1exit(S, ctx, out)
    assert out, "没有产出 T1 事件"
    e = out[0]
    assert e["sig"] == "T1", e
    assert e["grade"]["action"] == "sell", e["grade"]
    assert "止盈" in e["detail"] or "止损" in e["detail"], e["detail"]
    # 同票同类不重复
    out2 = []
    det._t1exit(S, ctx, out2)
    assert not out2, out2
    print("[t1_exit_live_test] OK")
    print(e["detail"])


if __name__ == "__main__":
    main()
