# -*- coding: utf-8 -*-
"""01/02 盘中题材/资金自测：任意时点的涨停最多概念 + 板块资金流（含缺失标记）。

零 token；真实 11/06 mood + 合成 sector_flow（不写正式目录）。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/market_brief_test.py
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime")]
import world_snapshot as WS  # noqa: E402

DAY = "2026-11-06"


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def main():
    # 1) 真实 11/06 mood：09:33 看到 09:30:45 快照；拆分概念 光伏 3 家
    t33 = WS.themes_now(DAY, "09:33:00")
    check("09:33 snapshot t=09:30:45", t33["t"] == "09:30:45", str(t33["t"]))
    check("09:33 exact top exists", bool(t33["exact"]), str(t33["exact"][:2]))
    pv = next((x for x in t33["concepts"] if x["concept"] == "光伏"), None)
    check("09:33 split 光伏 n=3", bool(pv) and pv["n"] == 3, str(pv))
    b33 = WS.market_brief(DAY, "09:33:00")
    check("01 brief has 涨停题材强弱", "涨停题材强弱" in b33 and "拆分概念" in b33, b33[:160])
    check("09:33 dynamic n exact", 1 <= t33.get("n_exact", 0) <= 12 and len(t33.get("exact") or []) == t33.get("n_exact"),
          f"n={t33.get('n_exact')}")
    check("09:33 ranked order", [x.get("rank") for x in (t33.get("exact") or [])] == list(range(1, t33.get("n_exact", 0) + 1)),
          str([x.get("rank") for x in (t33.get("exact") or [])]))

    # 2) 10:30：精确标签 绿电 3；拆分 光伏 6
    t30 = WS.themes_now(DAY, "10:30:00")
    top = (t30.get("top_exact") or {}).get("theme")
    pv30 = next((x for x in t30["concepts"] if x["concept"] == "光伏"), None)
    check("10:30 exact top=绿电 n=3", top == "绿电" and (t30["top_exact"] or {}).get("n") == 3, str(t30.get("top_exact")))
    check("10:30 split 光伏 n=6", bool(pv30) and pv30["n"] == 6, str(pv30))
    check("10:30 dynamic n >= core", t30.get("n_exact", 0) >= 3 and t30.get("n_concepts", 0) >= 3,
          f"n_exact={t30.get('n_exact')} n_concepts={t30.get('n_concepts')}")
    check("10:30 rank #1 = 绿电", (t30.get("exact") or [{}])[0].get("theme") == "绿电", str((t30.get("exact") or [{}])[0]))

    # 3) 真实 11/06 没有 sector_flow → 明确 missing，不拿 T-1 顶替
    fl = WS.flow_now(DAY, "10:30:00")
    check("11/06 flow missing", fl.get("quality") == "missing", str(fl.get("quality")))
    check("brief says flow missing", "板块资金流: 缺失" in WS.market_brief(DAY, "10:30:00"))

    # 3.5) 午评/午间涨停分析：按 CLS 发布时间 as-of，不是文件 mtime
    times = WS.midday_publish_times(DAY)
    check("midday publish times", times.get("午评") == "11:31:14" and times.get("午间涨停分析") == "11:38:47", str(times))
    check("10:30 midday not yet", WS.midday_now(DAY, "10:30:00").get("quality") == "missing")
    check("11:30 midday not yet", WS.midday_now(DAY, "11:30:00").get("quality") == "missing")
    m32 = WS.midday_now(DAY, "11:32:00", full=True)
    check("11:32 only 午评", list(m32["sections"]) == ["午评"] and "上涨 911" in (m32["sections"]["午评"].get("text") or ""), str(m32["sections"].keys()))
    m39 = WS.midday_now(DAY, "11:39:00")
    check("11:39 both sections", set(m39["sections"]) == {"午评", "午间涨停分析"}, str(m39["sections"].keys()))
    check("midday brief has themes", "光伏" in json.dumps(m39["brief"], ensure_ascii=False), str(m39["brief"]))
    b = WS.midday_block(DAY, "13:00:00")
    check("13:00 midday block full", "午间复盘" in b and "午间涨停分析" in b and len(b) > 3000, str(len(b)))

    # 4) 合成 sector_flow：任意时点读 ≤at 的最新快照；交叉“涨停最多概念×资金”
    tmp = ROOT / "scripts" / "temp" / "mktest" / DAY
    shutil.rmtree(tmp.parent, ignore_errors=True)
    tmp.mkdir(parents=True)
    shutil.copy(ROOT / "downloads" / "market" / DAY / "mood.jsonl", tmp / "mood.jsonl")
    rows = [
        {"t": "10:27:17", "kind": "industry", "src": "test",
         "items": [{"code": "BK1", "name": "电力", "pct": 0.8, "main_net_in": 9.4e8}]},
        {"t": "10:27:17", "kind": "concept", "src": "test",
         "items": [{"code": "BK3", "name": "光伏设备", "pct": 1.2, "main_net_in": 5.1e8},
                   {"code": "BK4", "name": "绿电", "pct": 0.9, "main_net_in": 2.2e8},
                   {"code": "BK5", "name": "商业航天", "pct": -1.1, "main_net_in": -3.3e8}]},
    ]
    with (tmp / "sector_flow.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    old = WS.MKT
    WS.MKT = ROOT / "scripts" / "temp" / "mktest"
    try:
        brief = WS.market_brief(DAY, "10:30:00")
        check("synthetic flow live", WS.flow_now(DAY, "10:30:00").get("quality") == "live")
        check("brief cross line", "涨停最多概念 × 板块资金" in brief and "光伏(涨停6家) +5.1亿" in brief, brief[-400:])
                # 10:30 之前 5 分钟应读不到 10:35 的快照
        with (tmp / "sector_flow.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": "10:35:00", "kind": "concept", "src": "test",
                                "items": [{"code": "BK9", "name": "未来", "pct": 9.9, "main_net_in": 9.9e9}]},
                               ensure_ascii=False) + "\n")
        check("as-of flow excludes future", "未来" not in json.dumps(WS.flow_now(DAY, "10:30:00"), ensure_ascii=False))
    finally:
        WS.MKT = old
        shutil.rmtree(ROOT / "scripts" / "temp" / "mktest", ignore_errors=True)

    print("\nmarket brief selftest: ALL PASS")


if __name__ == "__main__":
    main()
