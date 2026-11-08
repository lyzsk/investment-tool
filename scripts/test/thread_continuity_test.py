# -*- coding: utf-8 -*-
"""P1 自测：决策线程 / prev_decision 时间语义 / invalid_if 机械触发。

零 token，只读 11/06 历史；临时 thread 写在 2000-01-01，跑完删除。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/thread_continuity_test.py
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
                str(ROOT / "scripts" / "ontology" / "knowledge"),
                str(ROOT / "scripts" / "chain")]
import threads as TH  # noqa: E402
import thread_watch as TW  # noqa: E402
from mentor_consult import _prev_decision, _since_prev  # noqa: E402

DAY = "2026-11-06"
CODE = "002708"
CID = "8947962ca097c1ff"
BASE = ROOT / "results" / "_live" / DAY / "consult" / "liuyiqing" / CID


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def main():
    pack = json.loads((BASE / "pack.json").read_text(encoding="utf-8"))
    dec = json.loads((BASE / "slow06.json").read_text(encoding="utf-8"))["decision"]

    # 1) 线程时间语义：recorded_at 之前不可见，之后可见
    p2 = dict(pack)
    p2["at"] = "2000-01-01T09:41:01"
    p2["live02"] = {"book": {"p": 20.26}}
    p2["market_state"] = {"now": {"minute": {"high": 20.36, "low": 19.5}}}
    e = TH.from_decision(p2, dec, "deadbeef", "slow06", recorded_at="2000-01-01T09:45:30")
    TH.append(e, day="2000-01-01", skill="liuyiqing", code=CODE)
    check("thread not visible before recorded_at", TH.latest("2000-01-01", "liuyiqing", CODE, "09:44:00") is None)
    check("thread visible after recorded_at", TH.latest("2000-01-01", "liuyiqing", CODE, "09:46:00") is not None)
    shutil.rmtree(ROOT / "results" / "_live" / "2000-01-01", ignore_errors=True)

    # 2) 旧决策回填：action 里的“跌破均价线”要被解析出来
    rules, notes = TW.parse_rules(TH.backfill_from_ledger(DAY)[-1] if False else
                                  next(x for x in TH.load_all(DAY) if x.get("decision_id") == f"consult:{CID}"))
    kinds = {r["kind"] for r in rules}
    check("parse vwap_break from old action", "vwap_break" in kinds, str(kinds))
    check("parse price_above 20.69", any(r["kind"] == "price_above" and r.get("value") == 20.69 for r in rules), str(rules))

    # 3) 09:43:24 回放：002708 跌破均价 19.9449，触发 vwap_break
    TW.save_state(DAY, {})
    r = TW.run_once(DAY, "09:43:24", dry=True, reset=True, verbose=False, code=CODE)
    check("09:43 replay one thread", r["threads"] == 1, str(r))
    check("09:43 replay vwap_break", r["events"] >= 1 and "vwap_break" in r["kinds"], str(r))
    ev = [json.loads(x) for x in (ROOT / "results" / "_live" / DAY / "threads" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    hit = [x for x in ev if x.get("kind") == "vwap_break" and x.get("decision_id") == f"consult:{CID}"]
    check("vwap event actual values", bool(hit) and float(hit[-1]["现价"]) < float(hit[-1]["均价"]), str(hit[-1] if hit else None))

    # 4) time 规则只认到点后 15 分钟：09:43 不补推 09:25
    ev25 = TW.evaluate({"kind": "time", "value": "09:25"}, TH.load_all(DAY)[0], DAY, "09:43:24", {})
    ev40 = TW.evaluate({"kind": "time", "value": "09:40"}, TH.load_all(DAY)[0], DAY, "09:43:24", {})
    check("old time rule skipped", ev25.get("hit") is False, str(ev25))
    check("recent time rule hit", ev40.get("hit") is True, str(ev40))

    # 5) 09:46 prev_decision/since_prev
    prev = _prev_decision("liuyiqing", CODE, DAY, "09:46:00")
    check("prev_decision exists", bool(prev and prev.get("decision_id") == f"consult:{CID}"), str(prev)[:120])
    since = _since_prev(CODE, DAY, "09:46:00", prev)
    check("since_prev bars>0", bool(since and since.get("bars", 0) > 0), str(since)[:160])
    check("since_prev low 19.65", abs(float(since.get("low")) - 19.65) < 1e-6, str(since.get("low")))

    print("\nP1 thread continuity selftest: ALL PASS")


if __name__ == "__main__":
    main()
