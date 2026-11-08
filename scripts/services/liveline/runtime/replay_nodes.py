# -*- coding: utf-8 -*-
"""replay_nodes.py — 按历史时点跑同一个 skill 的 as-of 节点回放（P2 验收用）

和 paperline replay 的区别：
  - 不做模拟撮合/账本；只验证“每个时点只看到当时已发生的数据”、prev_decision/since_prev 连续、
    chain 输出是否随市场变化；节点之间用真实历史 as-of pack，不用旧 prompt 重放。
  - 隔离：写 results/_replay/live_<date>_<tag>/（thread/consult/ledger/ontology 副本），不污染正式 _live。
  - 默认 --dry 只建 pack（零 token）；--execute 才调模型，有 --budget-usd 硬上限。

用法：
  python replay_nodes.py --date 2026-11-06 --skill liuyiqing --code 002708 \
      --at 09:35,09:45,10:15 --dry
  python replay_nodes.py ... --execute --budget-usd 3
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = ROOT / "results" / "_live"
REPLAY = ROOT / "results" / "_replay"


def _setup(date, tag):
    base = REPLAY / f"live_{date}_{tag}"
    live_root = base / "live"
    db = base / "ontology.db"
    ledger = base / "ledger.db"
    if base.exists():
        shutil.rmtree(base)
    live_root.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "downloads" / "ontology" / "ontology.db", db)
    os.environ["LIVE_RESULTS_ROOT"] = str(live_root)
    os.environ["DECISION_LEDGER_DB"] = str(ledger)
    os.environ["WORLD_SNAPSHOT_PERSIST"] = "0"   # 回放不写正式 world/
    return base, live_root, db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--skill", default="liuyiqing")
    ap.add_argument("--code", default="002708")
    ap.add_argument("--at", default="09:35,09:45,10:15")
    ap.add_argument("--question", default="光洋股份怎么看：给当前BS点位、条件、置信和失效点；按我账户的等比例仓位给建议")
    ap.add_argument("--tag", default="nodes")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--budget-usd", type=float, default=3.0)
    ap.add_argument("--seed", default="", help="把正式 _live 的某个真实决策作为上一版 seed 进 replay thread，如 09:41")
    ap.add_argument("--seed-latency", type=int, default=269, help="真实链从 pack.at 到送达的秒数(11/06 约 269s)")
    a = ap.parse_args()
    base, live_root, db = _setup(a.date, a.tag)
    sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
                    str(ROOT / "scripts" / "ontology" / "knowledge"), str(ROOT / "scripts" / "chain")]
    from store import KnowledgeStore
    from mentor_consult import build_pack
    from full_chain import full_slow
    import threads as TH

    if a.seed:
        # 从正式 _live 找最接近 seed 时刻的同 skill/票决策；只复制 thread，不复制 case/ledger
        best = None
        for d in sorted((LIVE / a.date / "consult" / a.skill).glob("*")):
            try:
                p = json.loads((d / "pack.json").read_text(encoding="utf-8"))
                dec = json.loads((d / "slow06.json").read_text(encoding="utf-8"))["decision"]
            except (OSError, ValueError, KeyError):
                continue
            if str(p.get("code")) != a.code:
                continue
            at = str(p.get("at") or "")[11:19]
            if not at:
                continue
            diff = abs(int(at[:2]) * 60 + int(at[3:5]) - (int(a.seed[:2]) * 60 + int(a.seed[3:5])))
            if best is None or diff < best[0]:
                best = (diff, d.name, p, dec)
        if best:
            _, cid, p, dec = best
            import datetime as dt
            t0 = dt.datetime.strptime(f"{a.date}T{p['at'][11:19]}", "%Y-%m-%dT%H:%M:%S")
            delivered = (t0 + dt.timedelta(seconds=a.seed_latency)).isoformat(timespec="seconds")
            e = TH.from_decision(p, dec, cid, "slow06", recorded_at=delivered)
            TH.append(e, day=a.date, skill=a.skill, code=a.code)
            print(json.dumps({"seed": "ok", "cid": cid, "world_at": e.get("world_at"), "recorded_at": delivered,
                              "decision_id": e.get("decision_id")}, ensure_ascii=False))
        else:
            print(json.dumps({"seed": "not_found", "at": a.seed}, ensure_ascii=False), file=sys.stderr)

    nodes = [x.strip() for x in a.at.split(",") if x.strip()]
    out = base / "summary.jsonl"
    rows, spent = [], 0.0
    store = KnowledgeStore(db)
    try:
        for i, hm in enumerate(nodes):
            at = hm if len(hm) > 5 else hm + ":00"
            q = f"{a.question}（as-of {at} 回放节点 {i + 1}）"
            rec = {"at": at, "mode": "execute" if a.execute else "dry"}
            try:
                if a.execute:
                    r = full_slow(store, a.skill, a.code, q, a.date, at, base / "consult")
                    cost = float(r.get("cost_usd") or 0)
                    spent += cost
                    rec.update({"cost_usd": cost, "status": r.get("status"),
                                "decision": r.get("decision"), "stages": list((r.get("stages") or {}).keys())})
                    if spent > a.budget_usd:
                        rec["budget_stop"] = True
                else:
                    p = build_pack(store, a.skill, a.code, q, a.date, at)
                    ms = p.get("market_state") or {}
                    now = ms.get("now") or {}
                    rec.update({"snapshot_id": p.get("snapshot_id"),
                                "pack_kb": round(len(json.dumps(p, ensure_ascii=False).encode()) / 1024, 1),
                                "memory_zt": ((ms.get("memory") or {}).get("market") or {}).get("zt"),
                                "now_mood_zt": (((now.get("mood") or {}).get("value")) or {}).get("zt"),
                                "now_themes": [{"rank": x.get("rank"), "theme": x.get("theme"), "n": x.get("n"), "max_board": x.get("max_board")}
                                               for x in ((now.get("themes") or {}).get("ranked_exact") or [])],
                                "now_themes_n": ((now.get("themes") or {}).get("n_exact")),
                                "now_flow": (now.get("flow") or {}).get("quality"),
                                "signals": ((now.get("signals") or {}).get("subject_by_type")),
                                "prev_decision": (p.get("prev_decision") or {}).get("decision", {}).get("decision_id"),
                                "since_prev": (p.get("prev_decision") or {}).get("since_prev")})
                    (base / "packs").mkdir(exist_ok=True)
                    (base / "packs" / f"{hm.replace(':', '')}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
            except Exception as e:   # noqa: BLE001
                rec["error"] = f"{type(e).__name__}: {e}"
            rows.append(rec)
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(json.dumps(rec, ensure_ascii=False)[:800])
            if rec.get("budget_stop"):
                print(f"预算 ${a.budget_usd:.2f} 已超，停止后续节点", file=sys.stderr)
                break
    finally:
        store.close()
    print(json.dumps({"base": str(base), "nodes": len(rows), "spent_usd": round(spent, 4),
                      "summary": str(out)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
