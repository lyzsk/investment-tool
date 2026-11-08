# -*- coding: utf-8 -*-
"""ontology/backfill_chain.py — 把 MySQL chain_run/step/decision/rule 回填成决策账本（11/7；零 token）

chain_* 是 10/22 前的旧 paper 链历史底账；这里只读，不写业务库。
回填口径：
  world_at      = run_date + slot（0915/1000/…；review=15:30，精度 minute）
  triggered_at  = run.started_at 或 run.create_time
  decision_at   = chain_decision.create_time（我们何时做出）
  outcome_known = 07 step 的 file_mtime（我们何时知道结果）
  review_json   = 07 contract_json 的 root_causes / 多日核对 / 拟人对照 / 预案对照
  inputs       = chain_decision_rule 的 rule 事实 + run context 事实
所有记录标 backfilled=1，不假装当时就知道。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill")]
import ledger  # noqa: E402


def slot_time(slot):
    s = str(slot or "")
    if len(s) == 4 and s.isdigit():
        return f"{s[:2]}:{s[2:]}:00"
    if s in ("review", "07"):
        return "15:30:00"
    return "09:30:00"


def parse_json(x, default=None):
    try:
        return json.loads(x) if x else (default if default is not None else {})
    except (TypeError, ValueError):
        return default if default is not None else {}


def main():
    import manual_backfill as mb
    c = mb.db().cursor()
    c.execute("select id,skill,mode,run_date,slot,started_at,finished_at,market_state,debate_winner,create_time from chain_run order by id")
    runs = c.fetchall()
    c.execute("select id,run_id,skill,run_date,slot,action_idx,name,code,op,trigger_price,qty,anchor,cancel_below,stop_below,invalid_if,action_json,create_time from chain_decision order by id")
    decisions = c.fetchall()
    c.execute("select decision_id,rule_id,ctx from chain_decision_rule")
    rules = {}
    for did, rid, ctx in c.fetchall():
        rules.setdefault(did, []).append((rid, ctx))
    c.execute("select run_id,step,file_mtime,contract_json from chain_step where step='07'")
    reviews = {}
    for run_id, step, mtime, cj in c.fetchall():
        reviews[run_id] = (mtime.isoformat(timespec="seconds") if mtime else None, parse_json(cj, {}))
    by_run = {}
    for d in decisions:
        by_run.setdefault(d[1], []).append(d)
    n_dec = n_viol = 0
    for r in runs:
        rid, skill, mode, rdate, slot, started, finished, mstate, debate, created = r
        world = f"{rdate.isoformat()}T{slot_time(slot)}"
        context_fact = ledger.put_fact(
            fact_id=f"chain_run:{rid}", kind="context", subject=skill, predicate="chain_run",
            object=f"{rdate.isoformat()}:{slot}", valid_from=world, valid_precision="minute",
            recorded_at=(started or created).isoformat(timespec="seconds") if (started or created) else world,
            source_id=f"chain_run:{rid}", evidence=f"chain_run id={rid}")
        for d in by_run.get(rid, []):
            (did, run_id, dskill, ddate, dslot, aidx, name, code, op, trig, qty, anchor, cancel, stop,
             invalid_if, action_json, created_at) = d
            aj = parse_json(action_json, {})
            rv_time, rv = reviews.get(run_id, (None, {}))
            review = {k: rv.get(k) for k in ("root_causes", "多日核对", "拟人对照", "预案对照") if k in rv}
            dec_id = f"chain:{run_id}:{dslot}:{aidx}:{did}"
            inputs = [{"fact_id": context_fact["fact_id"], "role": "context"}]
            for rule_id, ctx in rules.get(did, []):
                f = ledger.put_fact(
                    fact_id=f"rule:{dskill}:{rule_id}", kind="rule", subject=dskill, predicate=rule_id,
                    object=ctx[:500], recorded_at=created_at.isoformat(timespec="seconds") if created_at else world,
                    source_id=f"chain_decision_rule:{did}", evidence=ctx[:500])
                inputs.append({"fact_id": f["fact_id"], "role": "evidence", "weight": 1.0})
            drow = ledger.log_decision(
                decision_id=dec_id, trace_id=f"chain_run:{run_id}", scheduled_for=world,
                triggered_at=(started or created_at).isoformat(timespec="seconds") if (started or created_at) else world,
                decision_at=created_at.isoformat(timespec="seconds") if created_at else world, world_at=world,
                skill=dskill, regime=mstate, scope=code, action=op,
                stance=(aj.get("why") or aj.get("style") or ""), orders=[aj] if aj else [],
                invalid_if=invalid_if, next_check=None, confidence_raw="", confidence_cap="候选",
                backfilled=1, outcome_known_at=rv_time, outcome={"review": review} if review else {},
                review=review, inputs=inputs)
            n_dec += 1
            try:
                px = float(trig) if trig not in (None, "", "-") else None
            except (TypeError, ValueError):
                px = None
            ledger.log_order(f"chainorder:{did}", dec_id, code, op, px, qty or 0, "suggested",
                             recorded_at=created_at.isoformat(timespec="seconds") if created_at else world)
            if drow.get("status") == "suspect":
                n_viol += 1
    print(json.dumps({"runs": len(runs), "decisions": n_dec, "suspect": n_viol,
                      "db": str(ledger.DB)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
