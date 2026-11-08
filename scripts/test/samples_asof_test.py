# -*- coding: utf-8 -*-
"""P3 自测：样本卡是 first_t as-of，不是收盘后标签；outcome 与 situation 分离。

零 token，只读 11/06 历史；输出到 scripts/temp，不覆盖正式 samples.jsonl。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/samples_asof_test.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "scripts" / "temp" / "samples_asof_test.jsonl"
sys.path[:0] = [str(ROOT / "scripts" / "ontology" / "knowledge")]
import dimensions as DM  # noqa: E402


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def main():
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "services" / "mentor" / "internal" / "samples_build.py"),
                        "--ledger", "liuyiqing", "--days", "2026-11-06", "--out", str(OUT)],
                       cwd=ROOT, capture_output=True, text=True)
    check("samples_build exit 0", r.returncode == 0, r.stderr[-300:])
    rows = [json.loads(x) for x in OUT.read_text(encoding="utf-8").splitlines() if x.strip()]
    check("11/06 samples exist", bool(rows), str(len(rows)))
    s = next(x for x in rows if x["code"] == "002086")
    sit, out = s["situation"], s["outcome"]
    check("situation as_of = first_t", sit["as_of"] == "2026-11-06T09:30:25", sit["as_of"])
    check("situation quality full", sit["quality"] == "full", sit["quality"])
    mc = sit.get("market_context") or {}
    check("situation has market_context", mc.get("quality") == "live" and ("a_share" in mc), str(mc)[:200])
    check("situation has asia/futures", bool(mc.get("asia")) and bool(mc.get("futures")), str(list((mc.get("asia") or {}).keys())) + str(list((mc.get("futures") or {}).keys())))
    check("situation has stock/mentor context", bool(sit.get("stock_context")) and bool(sit.get("mentor_context")), str(list(sit.keys())))
    check("situation uses first leg price", abs(float(sit["first_leg_px"]) - 3.75) < 1e-9, str(sit.get("first_leg_px")))
    check("situation high <= outcome high", float(sit["day_high_so_far"]) <= float(out["day"]["high"]) + 1e-9,
          f"{sit['day_high_so_far']} vs {out['day']['high']}")
    check("outcome has available_at", bool(out.get("available_at")), str(out.get("available_at")))
    check("outcome not inside situation", "close" not in sit and "next" not in sit, str(list(sit.keys())))

    # 关键：同一只票，as-of 与收盘的五维必须不同（002086 09:30 断板/退潮，收盘 2板/冰点）
    close_dims, _ = DM.build("2026-11-06", "002086")
    check("as-of position != close position", s["dimensions"]["position"] == "断板" and close_dims["position"] == "2板",
          f"asof={s['dimensions']['position']} close={close_dims['position']}")
    check("as-of cycle != close cycle", s["dimensions"]["cycle_stage"] == "退潮" and close_dims["cycle_stage"] == "冰点",
          f"asof={s['dimensions']['cycle_stage']} close={close_dims['cycle_stage']}")
    check("dimensions_as_of is first_t", s["dimensions_as_of"] == "2026-11-06T09:30:25", s["dimensions_as_of"])

    OUT.unlink(missing_ok=True)
    print("\nP3 samples as-of selftest: ALL PASS")


if __name__ == "__main__":
    main()
