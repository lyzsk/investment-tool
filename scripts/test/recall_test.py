# -*- coding: utf-8 -*-
"""P2 自测：失效重判入队 / 1 次每票每日 / 冻结 / 全局上限 / 假链消费。

不调用模型、不推微信；临时数据写在 2000-01-01，跑完删除。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/recall_test.py
"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime")]
import recall  # noqa: E402

DAY = "2000-01-01"


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def entry(code, decision_id="d1"):
    return {"thread_id": f"liuyiqing:{code}:{DAY}", "decision_id": decision_id, "skill": "liuyiqing",
            "code": code, "name": "测试", "world_at": f"{DAY}T09:41:01", "price": 20.26,
            "stance": "偏空防守", "action": "跌破均价线卖出", "invalid_if": "跌破均价线",
            "next_check": "10:30", "orders": []}


def main():
    shutil.rmtree(ROOT / "results" / "_live" / DAY, ignore_errors=True)
    os.environ["THREAD_RECALL"] = "1"
    os.environ["THREAD_RECALL_MAX"] = "1"
    os.environ["THREAD_RECALL_DAY_MAX"] = "2"
    hit = [{"rule": {"kind": "vwap_break"}, "现价": 19.65, "均价": 19.9449}]

    a1 = recall.enqueue(DAY, entry("002708", "d1"), hit, "09:43:24")
    check("first enqueue", a1.get("queued") is True, str(a1))
    a2 = recall.enqueue(DAY, entry("002708", "d1"), hit, "09:44:00")
    check("same thread frozen", a2.get("reason") == "frozen", str(a2))
    b = recall.enqueue(DAY, entry("002242", "d2"), hit, "09:44:10")
    check("second thread queued", b.get("queued") is True, str(b))
    c = recall.enqueue(DAY, entry("002086", "d3"), hit, "09:44:20")
    check("day cap blocks third", c.get("reason") == "day_cap", str(c))

    calls = []

    def fake(item, at):
        calls.append((item["thread_id"], at))
        return {"status": "ok", "decision": {"stance": "改判卖出", "action": "现价卖出", "invalid_if": "站回均价",
                                             "next_check": "10:30", "confidence": {"raw": "中"}, "order_gate": {}}}

    r = recall.run_pending(DAY, "09:45:00", chain_fn=fake, push=False)
    check("worker ran 2", len(r["ran"]) == 2, str(r))
    check("fake chain called 2", len(calls) == 2, str(calls))
    st = recall.load_state(DAY)
    check("both done", all(v.get("status") == "done" for v in st["threads"].values()), str(st["threads"]))
    check("thread cap after done", recall.enqueue(DAY, entry("002708", "d4"), hit, "09:46:00").get("reason") == "thread_cap")

    q = recall._question({"triggers": hit})
    check("question mentions prev_decision", "prev_decision" in q and "since_prev" in q, q[:120])
    check("queue file has 2", len(recall.queue(DAY)) == 2, str(len(recall.queue(DAY))))

    for k in ("THREAD_RECALL", "THREAD_RECALL_MAX", "THREAD_RECALL_DAY_MAX"):
        os.environ.pop(k, None)
    shutil.rmtree(ROOT / "results" / "_live" / DAY, ignore_errors=True)
    print("\nP2 recall selftest: ALL PASS")


if __name__ == "__main__":
    main()
