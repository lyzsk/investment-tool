# -*- coding: utf-8 -*-
"""P0 自测：同一 as_of 世界快照 / 分钟线 / 信号进 01 / 多票订单校验。

只读历史文件，零 token。断言“该发生的事发生了”，不是只看没报错。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/world_snapshot_test.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
                str(ROOT / "scripts" / "ontology" / "knowledge"),
                str(ROOT / "scripts" / "chain"),
                str(ROOT / "scripts" / "paperline" / "tools"),
                str(ROOT / "scripts" / "utils" / "lib")]
import world_snapshot as WS  # noqa: E402
from mentor_consult import fact01, validate_orders, _prev_decision, _since_prev  # noqa: E402

DAY = "2026-11-06"
CODE = "002708"
PACK = ROOT / "results" / "_live" / DAY / "consult" / "liuyiqing" / "8947962ca097c1ff" / "pack.json"


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def main():
    # 1) 09:35：现价 19.97（3秒 tick），最后一根完整分钟 19.91；S1 在、S7 不在
    w35 = WS.snapshot(DAY, "09:35:00", CODE, persist=False)
    check("09:35 book p=19.97", abs(float(w35["now"]["book"]["value"]["p"]) - 19.97) < 1e-6,
          str(w35["now"]["book"]["value"]["p"]))
    check("09:35 minute last=09:35/19.91", w35["now"]["minute"]["last_bar"] == "09:35"
          and abs(float(w35["now"]["minute"]["last_close"]) - 19.91) < 1e-6,
          f"{w35['now']['minute']['last_bar']} {w35['now']['minute']['last_close']}")
    sig35 = {r["sig"] for r in w35["now"]["signals"]["subject"]}
    check("09:35 subject signals = {S1}", sig35 == {"S1"}, str(sig35))
    check("09:35 memory zt=85 (T-1)", float(w35["memory"]["market"]["zt"]) == 85,
          str(w35["memory"]["market"]))

    # 2) 09:41：现价 20.26，S1+S7 都在；指数/情绪是 T 日 as_of
    w41 = WS.snapshot(DAY, "09:41:01", CODE, persist=False)
    check("09:41 book p=20.26", abs(float(w41["now"]["book"]["value"]["p"]) - 20.26) < 1e-6,
          str(w41["now"]["book"]["value"]["p"]))
    sig41 = {r["sig"] for r in w41["now"]["signals"]["subject"]}
    check("09:41 subject signals contains S1+S7", {"S1", "S7"} <= sig41, str(sig41))
    check("09:41 index pct≈-1.58", abs(float(w41["now"]["index"]["value"]["pct"]) + 1.58) < 0.05,
          str(w41["now"]["index"]["value"].get("pct")))
    check("09:41 mood zt=14", int(w41["now"]["mood"]["value"]["zt"]) == 14,
          str(w41["now"]["mood"]["value"].get("zt")))
    check("09:41 snapshot deterministic", w41["snapshot_id"] == WS.snapshot(DAY, "09:41:01", CODE, persist=False)["snapshot_id"])
    check("09:41 memory available_at <= as_of",
          str(w41["memory"].get("available_at")) <= "2026-11-06T09:41:01",
          str(w41["memory"].get("available_at")))

    # 3) 01：09:35 本票信号只有 S1；09:45 有 S7；现价是 3 秒 tick
    f35 = fact01("liuyiqing", CODE, DAY, "09:35:00")
    f45 = fact01("liuyiqing", CODE, DAY, "09:45:00")
    sub35 = f35.split("## 今日信号", 1)[-1].split("## 市场信号", 1)[0]
    sub45 = f45.split("## 今日信号", 1)[-1].split("## 市场信号", 1)[0]
    check("facts01 09:35 has S1", "S1 急跌后拉起" in sub35)
    check("facts01 09:35 no S7 subject", "S7 开盘冲高到位" not in sub35)
    check("facts01 09:35 price 19.970", "19.970" in f35)
    check("facts01 09:45 has S7", "S7 开盘冲高到位" in sub45)
    check("facts01 09:45 price 19.840", "19.840" in f45)

    # 4) levels 盘中读 live 分钟，不再说“没有分钟线”
    import key_levels as K
    lv = K.levels(CODE, DAY, None, "09:41:01")
    check("levels intraday source", (lv.get("盘中") or {}).get("来源") == "kline_minute_live", str(lv.get("盘中")))
    check("levels no '没有分钟线'", "没有分钟线" not in json.dumps(lv, ensure_ascii=False))
    check("levels intraday high 20.36", any(abs(float(x["价"]) - 20.36) < 1e-6 for x in lv["上方(近→远)"]),
          str(lv["上方(近→远)"][:2]))

    # 5) 线程：09:46 能看到 09:41 的决策 + 这 5 分钟实际变化
    prev = _prev_decision("liuyiqing", CODE, DAY, "09:46:00")
    check("prev_decision exists at 09:46", bool(prev and prev.get("decision_id")), str(prev)[:120])
    since = _since_prev(CODE, DAY, "09:46:00", prev)
    check("since_prev has bars", bool(since and since.get("bars", 0) > 0), str(since)[:200])
    check("since_prev actual high/low", since.get("high", 0) >= since.get("low", 0),
          f"high={since.get('high')} low={since.get('low')}")

    # 6) 多票订单：002708 两张过，600838/603955 四张因缺 code 被拒（不再拿 002708 涨跌停判错）
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    doc = json.loads((PACK.parent / "slow06.json").read_text(encoding="utf-8"))["decision"]
    orders = list(doc["orders"]) + [r["order"] for r in (doc.get("order_gate") or {}).get("rejected", [])]
    out = validate_orders(pack, {"orders": orders})
    accepted = [(o.get("code"), o.get("price")) for o in out["orders"]]
    check("orders accepted 002708 x2", accepted == [("002708", 20.83), ("002708", 20.96)], str(accepted))
    check("orders rejected 4 missing-code", len(out["order_gate"]["rejected"]) == 4,
          str([(r.get("code"), r["order"].get("price"), r["errors"][:1]) for r in out["order_gate"]["rejected"]]))

    print("\nP0 world snapshot selftest: ALL PASS")


if __name__ == "__main__":
    main()
