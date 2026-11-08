# -*- coding: utf-8 -*-
"""signal_grade_live_test.py — 断言 signals.py 的 _ev 真能挂上 grade(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/signal_grade_live_test.py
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
    S = SIG.St(meta.get("603657"))
    S.open = 32.0
    out = []
    print("meta:", {k: S.m.get(k) for k in ("prev", "up", "dn", "name")}, "open:", getattr(S, "open", None))
    det._ev(S, "603657", "09:31:33", "S11", 33.88, "test", out)
    assert out, "没有产出事件"
    e = out[0]
    assert "grade_error" not in e, e.get("grade_error")
    assert "grade" in e, e
    g = e["grade"]
    assert g["grade"] in ("a", "b", "c"), g
    assert g["action"] in ("buy", "watch", "sell", "avoid", "hold"), g
    assert g["invalid_if"], g
    print("[signal_grade_live_test] OK")
    print("sig=", e["sig"], "grade=", g["grade"], "action=", g["action"],
          "score=", g["score"], "reasons=", g["reasons"])


if __name__ == "__main__":
    main()
