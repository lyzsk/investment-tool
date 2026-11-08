# -*- coding: utf-8 -*-
"""S4a 实时题材位置/板高自测（零 token）：mood≤at 并集、无未来、分桶 odds。

用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/s4a_live_context_test.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "internal"),
                str(ROOT / "scripts" / "services" / "liveline" / "runtime")]
import signals as S  # noqa: E402
import world_snapshot as WS  # noqa: E402

DAY = "2026-11-06"


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def main():
    S.D_NOW["D"] = DAY
    early = WS.themes_union(DAY, "09:34:15")
    late = WS.themes_union(DAY, "15:00:00")
    check("union early has no 301697 (mood 未到)", "301697" not in early["code"], str(early["code"].get("301697")))
    check("union late has 301697 半导体/次新", late["code"].get("301697", {}).get("themes") == ["半导体", "次新"],
          str(late["code"].get("301697")))
    check("union early is not late (no lookahead)", early["t"] != late["t"], f"{early['t']} / {late['t']}")

    e = {"t": "09:47:27", "code": "002045", "name": "国光电器"}
    role, hb = S._s4a_live_role(e)
    check("002045 role=支线", role == "支线", str(role))
    check("002045 board=2~3板", hb == "2~3板", str(hb))
    ctx = S._s4a_ctx(e)
    check("002045 odds 分桶 n>=20", bool(ctx) and ctx[1] >= 20, str(ctx))

    # 早盘 mood 未覆盖 → 明确无题材，不拿未来补
    e2 = {"t": "09:34:15", "code": "301697", "name": "贝特利"}
    role2, hb2 = S._s4a_live_role(e2)
    check("09:34 301697 题材未知", role2 == "无题材" and hb2 is None, f"{role2}/{hb2}")

    # 真实 S4a 日志：至少一条能分到 role/h
    rows = [json.loads(l) for l in (ROOT / "results" / "_live" / DAY / "signals.jsonl").open(encoding="utf-8")
            if '"S4a"' in l]
    hit = [(r.get("code"), S._s4a_live_role(r)) for r in rows]
    hit = [x for x in hit if x[1][0] in ("主线", "支线")]
    check("真实日志有 role 命中", bool(hit), str(hit[:3]))
    print(f"OK {len(rows)} 条 S4a，{len(hit)} 条可定位题材；early/late union {early['t']}/{late['t']}")


if __name__ == "__main__":
    main()
