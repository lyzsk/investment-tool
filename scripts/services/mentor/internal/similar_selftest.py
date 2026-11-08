# -*- coding: utf-8 -*-
"""similar_selftest.py — 五维硬门槛/部分情境回归（零 token）

断言：
- 返回的 gate 只能是 same_context / partial_context / pattern_only
- same_context 不得带 unknown
- partial_context 至少 2 个已知维真正对上（防只凭票型硬凑）
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "ontology" / "knowledge"), str(ROOT / "scripts" / "services" / "mentor" / "internal"), str(ROOT / "scripts" / "services" / "liveline" / "internal"), str(ROOT / "scripts" / "utils" / "lib")]
import dimensions as DM  # noqa: E402
import similar as SM  # noqa: E402

SKILLS = ("liuyiqing", "zhiyingjuexin", "buchitudou0", "taoge", "lubenyuan")


def main():
    dims, _ = DM.build("2026-11-03", "603533")
    bad = []
    for sk in SKILLS:
        rows = SM.similar(sk, "603533", dims, day="2026-11-03", n=5)
        for r in rows:
            g = r.get("gate")
            if g not in ("same_context", "partial_context", "pattern_only"):
                bad.append((sk, "bad_gate", g))
            if g == "same_context" and r.get("unknown"):
                bad.append((sk, "same_has_unknown", r.get("unknown")))
            if g == "partial_context" and SM._known_matches(dims, r["sample"].get("dimensions") or {}) < 2:
                bad.append((sk, "partial_too_weak", r["sample"].get("date")))
        print(sk, len(rows), [r.get("gate") for r in rows])
    if bad:
        print("FAIL", bad)
        return 1
    print("similar selftest OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
