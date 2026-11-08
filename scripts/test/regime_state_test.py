# -*- coding: utf-8 -*-
"""regime_state 自测（零 token）：状态向量、概率、hysteresis、as-of 字段。

前置：先跑
  scripts/.venv/Scripts/python.exe -X utf8 scripts/services/market/internal/regime_state.py --since 2024-06-01
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/regime_state_test.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
import regime_state as RS  # noqa: E402

OUT = ROOT / "downloads" / "market" / "regime" / "regime_state.json"
STATES = set(RS.STATES)


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def main():
    check("state file exists", OUT.exists(), str(OUT))
    d = json.loads(OUT.read_text(encoding="utf-8"))
    check("history >= 500 days", len(d) >= 500, str(len(d)))
    days = sorted(d)
    check("contains 11/06", "2026-11-06" in d, days[-1])

    bad_prob, bad_state, bad_asof = [], [], []
    for day in days:
        r = d[day]
        if abs(sum(r["probs"].values()) - 1.0) > 0.002:
            bad_prob.append(day)
        if r["state"] not in STATES:
            bad_state.append((day, r.get("state")))
        if not str(r.get("as_of", "")).startswith(day):
            bad_asof.append((day, r.get("as_of")))
    check("probs sum to 1", not bad_prob, str(bad_prob[:3]))
    check("state in known set", not bad_state, str(bad_state[:3]))
    check("as_of is same day (no future)", not bad_asof, str(bad_asof[:3]))

    r6 = d["2026-11-06"]
    check("11/06 risk-off probability > risk-on",
          r6["probs"]["普跌"] + r6["probs"]["冰点"] > r6["probs"]["普涨"] + r6["probs"]["分化"],
          str(r6["probs"]))
    check("11/06 vector has six dims",
          set(r6["vector"]) == {"trend", "breadth", "sentiment", "theme", "style", "global"},
          str(set(r6["vector"])))
    check("11/06 has source/as_of", bool(r6.get("source")) and r6.get("as_of") == "2026-11-06T15:00:00")
    check("11/06 breadth raw ~ 13.7%", abs(r6["vector"]["breadth"]["raw"]["up_ratio"] - 0.1372) < 0.02,
          str(r6["vector"]["breadth"]["raw"]))

    # hysteresis：至少有一次 pending（不是每天硬切），且 changed 只发生在状态变了时
    pend = [x for x in days if d[x]["hysteresis"].get("status") == "pending"]
    check("hysteresis has pending days", len(pend) >= 1, str(len(pend)))
    changed_bad = [days[i] for i in range(1, len(days))
                   if d[days[i]]["changed"] and d[days[i]].get("state") == d[days[i - 1]].get("state")]
    check("changed implies state change", not changed_bad, str(changed_bad[:3]))

    # 11/02 是修复日：前一日状态偏弱 + 当日广度强
    r2 = d["2026-11-02"]
    check("11/02 repair flag", bool(r2.get("repair")), f"state={r2['state']} up={r2['vector']['breadth']['raw']['up_ratio']}")
    check("11/02 breadth strong", r2["vector"]["breadth"]["raw"]["up_ratio"] >= 0.70,
          str(r2["vector"]["breadth"]["raw"]))

    check("get/prev helpers", RS.get("2026-11-06") is not None and RS.prev("2026-11-06")[0] == "2026-11-05",
          str(RS.prev("2026-11-06")[0]))
    print(f"\n{len(d)} days OK; states={dict((s, sum(1 for x in days if d[x]['state'] == s)) for s in RS.STATES)}")


if __name__ == "__main__":
    main()
