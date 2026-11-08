# -*- coding: utf-8 -*-
"""ontology/backfill_consult.py — 回填历史 consult slow06 决策（11/7；零 token）

口径：只取 slow06/slow.json 的最终 decision；decision_at = pack.at（当时开始决策的时刻），
price = pack.live02.book.p；context/evidence 建 fact；备选取 slow04 candidates。
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import ledger as DL  # noqa: E402


def jl(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def main():
    n = 0
    for day_dir in sorted((ROOT / "results" / "_live").glob("20*")):
        day = day_dir.name
        for f in sorted((day_dir / "consult").glob("*/*/slow06.json")):
            d = jl(f, {}) or {}
            dec = d.get("decision") or {}
            if not dec:
                continue
            cid = f.parent.name
            pack = jl(f.parent / "pack.json", {}) or {}
            skill = pack.get("skill") or f.parent.parent.name
            code = str(pack.get("code") or "")[-6:]
            if not code:
                continue
            at = pack.get("at") or f"{day}T09:30:00"
            live = pack.get("live02") or {}
            price = (live.get("book") or {}).get("p")
            ctx = ((pack.get("knowledge") or {}).get("context") or {})
            inputs = []
            if ctx.get("context_id"):
                cf = DL.put_fact(fact_id=f"context:{ctx['context_id']}", kind="context", subject=code,
                                 predicate="context", object=ctx.get("context_id"),
                                 valid_from=ctx.get("as_of"), recorded_at=at,
                                 source_id=f"consult:{day}:{skill}", evidence=json.dumps(ctx, ensure_ascii=False)[:1000])
                inputs.append({"fact_id": cf["fact_id"], "role": "context"})
            for ev in (dec.get("evidence") or [])[:20]:
                h = hashlib.sha1(str(ev).encode("utf-8")).hexdigest()[:16]
                ef = DL.put_fact(fact_id=f"evidence:consult:{cid}:{h}", kind="evidence", subject=code,
                                 predicate="evidence", object=str(ev)[:500], recorded_at=at,
                                 source_id=f"consult:{day}:{skill}", evidence=str(ev)[:1000])
                inputs.append({"fact_id": ef["fact_id"], "role": "evidence"})
            alts = []
            slow04 = jl(f.parent / "slow04.json", {}) or {}
            for c in ((slow04.get("candidates") or []) if isinstance(slow04.get("candidates"), list) else []):
                if isinstance(c, dict) and c.get("code") and c.get("code") != code:
                    alts.append({"skill": skill, "status": "considered",
                                 "reason": f"candidate {c.get('code')} {c.get('direction') or ''}"})
            DL.log_decision(decision_id=f"consult:{cid}", trace_id=f"consult:{cid}",
                            scheduled_for=at, triggered_at=at, decision_at=at, world_at=at,
                            skill=skill, regime=((ctx.get("dimensions") or {}).get("cycle_stage")),
                            scope=code, action=dec.get("stance") or dec.get("action"),
                            stance=dec.get("stance"), orders=dec.get("orders") or [],
                            invalid_if=dec.get("invalid_if"), next_check=dec.get("next_check"),
                            confidence_raw=((dec.get("confidence") or {}).get("raw") if isinstance(dec.get("confidence"), dict) else dec.get("confidence")),
                            confidence_cap=((dec.get("confidence") or {}).get("mechanical_cap") if isinstance(dec.get("confidence"), dict) else None),
                            price=price, backfilled=1, inputs=inputs, alternatives=alts)
            n += 1
    print(json.dumps({"consult_backfilled": n, "db": str(DL.DB)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
