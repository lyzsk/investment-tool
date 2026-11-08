# -*- coding: utf-8 -*-
"""threads.py — 决策线程（P1，零 token；2026-11-07 用户批）

一次决策 = 线程里的一行；下一次决策能看到：
  - 上一版针对哪个世界时刻(world_at)、什么时候送达(recorded_at)
  - 上一版的 stance/action/orders/invalid_if/next_check
  - 两次快照之间的实际变化(delta)

落盘：results/_live/<day>/threads/<skill>_<code>.jsonl（append-only）
兼容：11/07 之前的旧决策没有 thread 文件，thread_watch 会从 decision ledger 回填只读视图。
"""
import datetime as dt
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = Path(os.environ.get("LIVE_RESULTS_ROOT", str(ROOT / "results" / "_live")))


def path(day, skill, code):
    d = LIVE / day / "threads"
    return d / f"{skill}_{code}.jsonl"


def _read(p):
    out = []
    if not Path(p).exists():
        return out
    with Path(p).open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def append(entry, day=None, skill=None, code=None):
    day = day or str(entry.get("day") or (entry.get("world_at") or "")[:10])
    skill = skill or str(entry.get("skill") or "")
    code = code or str(entry.get("code") or "")
    p = path(day, skill, code)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def entries(day, skill=None, code=None):
    out = []
    d = LIVE / day / "threads"
    if not d.exists():
        return out
    for p in sorted(d.glob("*.jsonl")):
        stem = p.stem
        if "_" not in stem:
            continue
        sk, cd = stem.split("_", 1)
        if skill and sk != skill:
            continue
        if code and cd != code:
            continue
        out += _read(p)
    out.sort(key=lambda x: (str(x.get("world_at") or ""), str(x.get("recorded_at") or "")))
    return out


def _hhmmss(x):
    s = str(x or "")
    return s[11:19] if len(s) >= 19 else s


def latest(day, skill, code, at):
    """as_of 之前已经可读、且世界时间在 as_of 之前的最近一条；没有=空。"""
    at = str(at)[:8]
    rows = []
    for e in entries(day, skill, code):
        w = str(e.get("world_at") or "")
        avail = str(e.get("available_at") or e.get("recorded_at") or e.get("decision_at") or "")
        if w[:10] != day:
            continue
        if w[11:19] >= at:
            continue
        if avail and avail[:10] == day and avail[11:19] > at:
            continue
        rows.append(e)
    return rows[-1] if rows else None


def from_decision(pack, payload, cid, stage, recorded_at=None):
    """把一次 06 决策变成 thread 行。payload 是过了 G1~G7 的 decision。"""
    now = recorded_at or dt.datetime.now().isoformat(timespec="seconds")
    skill, code = pack.get("skill"), pack.get("code")
    world_at = pack.get("at") or now
    prev = ((pack.get("prev_decision") or {}).get("decision") or {})
    live = pack.get("live02") or {}
    noww = (pack.get("market_state") or {}).get("now") or {}
    minute = noww.get("minute") or {}
    book = (live.get("book") or {})
    return {
        "thread_id": f"{skill}:{code}:{world_at[:10]}",
        "decision_id": f"consult:{cid}", "trace_id": f"consult:{cid}",
        "skill": skill, "code": code, "name": pack.get("name") or "",
        "day": world_at[:10], "stage": stage,
        "world_at": world_at, "recorded_at": now, "available_at": now,
        "snapshot_id": pack.get("snapshot_id"),
        "prev_decision_id": prev.get("decision_id"),
        "stance": payload.get("stance"), "action": payload.get("action"),
        "orders": payload.get("orders") or [], "conditional_orders": payload.get("conditional_orders") or [],
        "order_gate": payload.get("order_gate") or {},
        "invalid_if": payload.get("invalid_if"), "next_check": payload.get("next_check"),
        "invalid_if_rules": payload.get("invalid_if_rules") or [],
        "confidence": payload.get("confidence"),
        "price": book.get("p"), "day_high_ref": minute.get("high"), "day_low_ref": minute.get("low"),
        "delta": (pack.get("prev_decision") or {}).get("since_prev"),
        "status": "ok",
        "source": "consult",
    }


def backfill_from_ledger(day):
    """旧决策没有 thread 文件时，从 decision ledger 生成只读视图；用于 P1 回放/兼容。"""
    try:
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        from ontology import ledger as DL
        c = DL.db()
        rows = c.execute("""select decision_id,world_at,recorded_at,decision_at,snapshot_id,prev_decision_id,
                                   skill,scope,stance,action,orders_json,invalid_if,next_check,price,confidence_raw
                            from decision where world_at>=? and world_at<? and decision_id not like 'focus:%'
                            order by world_at""",
                         (f"{day}T00:00:00", f"{day}T23:59:59")).fetchall()
        c.close()
    except Exception:
        return []
    out = []
    for r in rows:
        d = dict(zip(["decision_id", "world_at", "recorded_at", "decision_at", "snapshot_id", "prev_decision_id",
                      "skill", "code", "stance", "action", "orders_json", "invalid_if", "next_check", "price",
                      "confidence_raw"], r))
        try:
            d["orders"] = json.loads(d.pop("orders_json") or "[]")
        except ValueError:
            d["orders"] = []
        # 旧 ledger 只存了 stance 到 action 列；06 全文在 slow06.json，回填时补 action/invalid_if_rules/orders
        did = str(d.get("decision_id") or "")
        if did.startswith("consult:"):
            cid = did.split(":", 1)[1]
            f = LIVE / day / "consult" / str(d.get("skill") or "") / cid / "slow06.json"
            try:
                dec = (json.loads(f.read_text(encoding="utf-8")) or {}).get("decision") or {}
            except (OSError, ValueError):
                dec = {}
            for k in ("action", "invalid_if", "next_check", "stance", "orders", "conditional_orders",
                      "invalid_if_rules", "order_gate", "confidence"):
                if dec.get(k) is not None:
                    d[k] = dec[k]
        d["thread_id"] = f"{d.get('skill')}:{d.get('code')}:{day}"
        d["recorded_at"] = d.get("recorded_at") or d.get("decision_at")
        d["available_at"] = d["recorded_at"]
        d["status"] = "ok"
        d["source"] = "ledger_backfill"
        d["delta"] = None
        d["invalid_if_rules"] = []
        out.append(d)
    return out


def load_all(day):
    """thread 文件 + ledger 回填，按 decision_id 去重（thread 文件优先）。"""
    seen, out = set(), []
    for e in entries(day):
        seen.add(str(e.get("decision_id") or ""))
        out.append(e)
    for e in backfill_from_ledger(day):
        if str(e.get("decision_id") or "") in seen:
            continue
        seen.add(str(e.get("decision_id") or ""))
        out.append(e)
    out.sort(key=lambda x: (str(x.get("world_at") or ""), str(x.get("recorded_at") or "")))
    return out
