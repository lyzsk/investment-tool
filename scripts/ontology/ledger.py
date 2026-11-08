# -*- coding: utf-8 -*-
"""ontology/ledger.py — 决策账本 v1（11/7；零 token，append-only）

两根时钟：
  fact.valid_from/valid_to      = 事实在世界里何时成立（世界时钟）
  fact.recorded_at/invalidated_at = 我们何时知道 / 何时不再相信（记录时钟）
决策五时间：planned_at / scheduled_for / triggered_at / decision_at / outcome_known_at。

用法：
  python scripts/ontology/ledger.py --selftest
  python scripts/ontology/ledger.py --why <decision_id>
  python scripts/ontology/ledger.py --replay <decision_id>
  python scripts/ontology/ledger.py --queue
代码：from ontology.ledger import log_decision, put_fact, why, replay, validate_decision
"""
import argparse
import datetime as dt
import json
import os
import sqlite3
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = Path(os.environ.get("DECISION_LEDGER_DB", ROOT / "results" / "decisions" / "ledger.db"))
ONTOLOGY = Path(__file__).with_name("ontology.yaml")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fact(
 fact_id TEXT PRIMARY KEY, kind TEXT, subject TEXT, predicate TEXT, object TEXT,
 valid_from TEXT, valid_to TEXT, valid_precision TEXT, attested_from TEXT, attested_to TEXT,
 recorded_at TEXT NOT NULL, invalidated_at TEXT, source_id TEXT, confidence REAL DEFAULT 1.0,
 supersedes TEXT, proposed_predicate TEXT, evidence TEXT
);
CREATE INDEX IF NOT EXISTS ix_fact_subject ON fact(subject, kind, recorded_at);
CREATE INDEX IF NOT EXISTS ix_fact_recorded ON fact(recorded_at);

CREATE TABLE IF NOT EXISTS decision(
 decision_id TEXT PRIMARY KEY, trace_id TEXT,
 planned_at TEXT, scheduled_for TEXT, triggered_at TEXT,
 decision_at TEXT NOT NULL, world_at TEXT NOT NULL,
 recorded_at TEXT, snapshot_id TEXT, prev_decision_id TEXT,
 skill TEXT, regime TEXT, scope TEXT, action TEXT, stance TEXT, price REAL,
 orders_json TEXT, invalid_if TEXT, next_check TEXT,
 confidence_raw TEXT, confidence_cap TEXT,
 backfilled INTEGER DEFAULT 0,
 outcome_known_at TEXT, outcome_json TEXT, review_json TEXT,
 status TEXT DEFAULT 'ok'
);
CREATE INDEX IF NOT EXISTS ix_decision_time ON decision(decision_at, world_at);
CREATE INDEX IF NOT EXISTS ix_decision_skill ON decision(skill, regime);

CREATE TABLE IF NOT EXISTS decision_input(
 decision_id TEXT, fact_id TEXT, role TEXT DEFAULT 'evidence', weight REAL DEFAULT 1.0,
 recorded_at TEXT, valid_from TEXT, valid_to TEXT,
 PRIMARY KEY(decision_id, fact_id, role)
);
CREATE TABLE IF NOT EXISTS decision_alternative(
 decision_id TEXT, skill TEXT, status TEXT, reason TEXT,
 PRIMARY KEY(decision_id, skill)
);
CREATE TABLE IF NOT EXISTS ontology_violation(
 id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, decision_id TEXT, rule TEXT,
 severity TEXT, detail TEXT, resolved_at TEXT,
 UNIQUE(decision_id, rule, detail)
);
CREATE TABLE IF NOT EXISTS pending_decision(
 decision_id TEXT PRIMARY KEY, reason TEXT, created_at TEXT, resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS decision_review(
 id INTEGER PRIMARY KEY AUTOINCREMENT, decision_id TEXT, at TEXT, cause TEXT, note TEXT,
 UNIQUE(decision_id, cause, note)
);
CREATE TABLE IF NOT EXISTS trade_order(
 order_id TEXT PRIMARY KEY, decision_id TEXT, code TEXT, side TEXT, px REAL, qty REAL,
 status TEXT, recorded_at TEXT, filled_at TEXT
);
CREATE TABLE IF NOT EXISTS fill(
 fill_id TEXT PRIMARY KEY, order_id TEXT, code TEXT, side TEXT, px REAL, qty REAL,
 filled_at TEXT, recorded_at TEXT, source TEXT
);
"""


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB))
    c.executescript(SCHEMA)
    cols = {r[1] for r in c.execute("pragma table_info(decision)")}
    for col, typ in (("backfilled", "integer default 0"), ("status", "text default 'ok'"),
                     ("outcome_known_at", "text"), ("outcome_json", "text"), ("review_json", "text"),
                     ("price", "real"), ("recorded_at", "text"), ("snapshot_id", "text"),
                     ("prev_decision_id", "text")):
        if col not in cols:
            c.execute(f"alter table decision add column {col} {typ}")
    return c


def put_fact(*, kind, subject, predicate=None, object=None, valid_from=None, valid_to=None,
             valid_precision=None, attested_from=None, attested_to=None, recorded_at=None,
             invalidated_at=None, source_id=None, confidence=1.0, supersedes=None,
             proposed_predicate=None, evidence="", fact_id=None):
    """append-only 写一条事实；同 fact_id 已存在则返回已有行，不覆盖。"""
    c = db()
    try:
        fid = fact_id or f"fact:{kind}:{subject}:{uuid.uuid4().hex[:12]}"
        c.execute("""INSERT OR IGNORE INTO fact(fact_id,kind,subject,predicate,object,valid_from,valid_to,
                     valid_precision,attested_from,attested_to,recorded_at,invalidated_at,source_id,confidence,
                     supersedes,proposed_predicate,evidence) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (fid, kind, str(subject), predicate, None if object is None else str(object), valid_from, valid_to,
                   valid_precision, attested_from, attested_to, recorded_at or now(), invalidated_at,
                   source_id, confidence, supersedes, proposed_predicate, evidence))
        c.commit()
        return dict(zip([x[0] for x in c.execute("select * from fact where fact_id=?", (fid,)).description],
                        c.execute("select * from fact where fact_id=?", (fid,)).fetchone()))
    finally:
        c.close()


def add_input(c, decision_id, fact_id, role="evidence", weight=1.0, recorded_at=None, valid_from=None, valid_to=None):
    row = c.execute("select recorded_at,valid_from,valid_to from fact where fact_id=?", (fact_id,)).fetchone()
    if row is None:
        return False
    c.execute("""INSERT OR IGNORE INTO decision_input(decision_id,fact_id,role,weight,recorded_at,valid_from,valid_to)
                 VALUES(?,?,?,?,?,?,?)""",
              (decision_id, fact_id, role, weight, recorded_at or row[0], valid_from if valid_from is not None else row[1],
               valid_to if valid_to is not None else row[2]))
    return True


def add_alternative(c, decision_id, skill, status="considered", reason=""):
    c.execute("INSERT OR IGNORE INTO decision_alternative(decision_id,skill,status,reason) VALUES(?,?,?,?)",
              (decision_id, skill, status, reason))


def log_decision(*, decision_id=None, trace_id=None, planned_at=None, scheduled_for=None, triggered_at=None,
                 decision_at=None, world_at=None, recorded_at=None, snapshot_id=None, prev_decision_id=None,
                 skill=None, regime=None, scope=None, action=None, stance=None,
                 orders=None, invalid_if=None, next_check=None, confidence_raw=None, confidence_cap=None,
                 backfilled=0, outcome_known_at=None, outcome=None, review=None, inputs=None, alternatives=None,
                 price=None, validate=True):
    """写一条决策；同 decision_id 已存在 = 幂等返回，不覆盖（append-only）。"""
    c = db()
    try:
        decision_at = decision_at or now()
        world_at = world_at or decision_at
        did = decision_id or f"dec:{decision_at[:10]}:{uuid.uuid4().hex[:12]}"
        cur = c.execute("select * from decision where decision_id=?", (did,)).fetchone()
        if cur is not None:
            return dict(zip([x[0] for x in c.execute("select * from decision where decision_id=?", (did,)).description], cur))
        c.execute("""INSERT INTO decision(decision_id,trace_id,planned_at,scheduled_for,triggered_at,decision_at,world_at,
                     recorded_at,snapshot_id,prev_decision_id,
                     skill,regime,scope,action,stance,price,orders_json,invalid_if,next_check,confidence_raw,confidence_cap,
                     backfilled,outcome_known_at,outcome_json,review_json,status)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (did, trace_id or f"trace:{uuid.uuid4().hex[:12]}", planned_at, scheduled_for, triggered_at,
                   decision_at, world_at, recorded_at or now(), snapshot_id, prev_decision_id,
                   skill, regime, str(scope or ""), action, stance, price,
                   json.dumps(orders or [], ensure_ascii=False), invalid_if, next_check,
                   str(confidence_raw or ""), str(confidence_cap or ""), int(backfilled),
                   outcome_known_at, json.dumps(outcome or {}, ensure_ascii=False),
                   json.dumps(review or {}, ensure_ascii=False), "ok"))
        for x in inputs or []:
            if isinstance(x, dict) and x.get("fact_id"):
                add_input(c, did, x["fact_id"], x.get("role", "evidence"), x.get("weight", 1.0),
                          x.get("recorded_at"), x.get("valid_from"), x.get("valid_to"))
        for x in alternatives or []:
            if isinstance(x, dict) and x.get("skill"):
                add_alternative(c, did, x["skill"], x.get("status", "considered"), x.get("reason", ""))
        c.commit()
        if validate:
            validate_decision(did, conn=c)
        st = c.execute("select status from decision where decision_id=?", (did,)).fetchone()
        if st and st[0] == "suspect":
            c.execute("INSERT OR IGNORE INTO pending_decision(decision_id,reason,created_at) VALUES(?,?,?)",
                      (did, "ontology violation", now()))
            c.commit()
        row = c.execute("select * from decision where decision_id=?", (did,)).fetchone()
        return dict(zip([x[0] for x in c.execute("select * from decision where decision_id=?", (did,)).description], row))
    finally:
        c.close()


def _violation(c, decision_id, rule, severity, detail):
    c.execute("INSERT OR IGNORE INTO ontology_violation(at,decision_id,rule,severity,detail) VALUES(?,?,?,?,?)",
              (now(), decision_id, rule, severity, detail[:1000]))


def _ontology():
    try:
        import yaml
        return yaml.safe_load(ONTOLOGY.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def validate_decision(decision_id, conn=None):
    """按 ontology.yaml 的 axiom 检查；违规写 ontology_violation，不丢弃决策。
    只应用 when=decision_uses_fact / decision_uses_context 的 axiom；order/fill 规则待订单表接入。"""
    c = conn or db()
    try:
        d = c.execute("select * from decision where decision_id=?", (decision_id,)).fetchone()
        if d is None:
            return {"ok": False, "error": "no decision"}
        dcols = [x[0] for x in c.execute("select * from decision where decision_id=?", (decision_id,)).description]
        D = dict(zip(dcols, d))
        from types import SimpleNamespace
        dns = SimpleNamespace(**D)
        axioms = [a for a in (_ontology().get("axioms") or []) if a.get("id")]
        bad = 0
        rows = c.execute("""select i.fact_id,i.role,i.recorded_at,i.valid_from,i.valid_to,
                                   f.recorded_at,f.invalidated_at,f.valid_from,f.valid_to
                            from decision_input i left join fact f on f.fact_id=i.fact_id
                            where i.decision_id=?""", (decision_id,)).fetchall()
        for r in rows:
            fid, role, i_rec, i_vf, i_vt, f_rec, f_inv, f_vf, f_vt = r
            if f_rec is None:
                _violation(c, decision_id, "missing_fact", "error", f"{fid} 不存在")
                bad += 1
                continue
            fns = SimpleNamespace(fact_id=fid, role=role, recorded_at=i_rec or f_rec,
                                  valid_from=i_vf if i_vf is not None else f_vf,
                                  valid_to=i_vt if i_vt is not None else f_vt,
                                  invalidated_at=f_inv)
            rel = "decision_uses_context" if role == "context" else "decision_uses_fact"
            for ax in axioms:
                if ax.get("when") != rel:
                    continue
                try:
                    ok = bool(eval(str(ax.get("check") or "True"), {"__builtins__": {}},
                                   {"fact": fns, "context": fns, "decision": dns}))
                except Exception as e:   # noqa: BLE001
                    ok = False
                    detail = f"{fid} 校验表达式失败: {type(e).__name__}: {e}"
                else:
                    detail = f"{fid} 不满足 {ax.get('check')}"
                if not ok:
                    sev = ax.get("severity", "warn")
                    _violation(c, decision_id, ax.get("id"), sev, detail)
                    if sev == "error":
                        bad += 1
        c.execute("update decision set status=? where decision_id=?", ("suspect" if bad else "ok", decision_id))
        c.commit()
        return {"ok": bad == 0, "errors": bad, "decision_id": decision_id}
    finally:
        if conn is None:
            c.close()

def why(decision_id):
    c = db()
    try:
        d = c.execute("select * from decision where decision_id=?", (decision_id,)).fetchone()
        if d is None:
            return {"ok": False, "error": "no decision"}
        cols = [x[0] for x in c.execute("select * from decision where decision_id=?", (decision_id,)).description]
        out = dict(zip(cols, d))
        out["inputs"] = [dict(zip([x[0] for x in c.execute("select * from decision_input limit 0").description], r))
                         for r in c.execute("select * from decision_input where decision_id=? order by role,fact_id", (decision_id,))]
        out["alternatives"] = [dict(zip(["decision_id", "skill", "status", "reason"], r))
                               for r in c.execute("select * from decision_alternative where decision_id=?", (decision_id,))]
        out["violations"] = [dict(zip(["id", "at", "decision_id", "rule", "severity", "detail", "resolved_at"], r))
                             for r in c.execute("select * from ontology_violation where decision_id=? order by id", (decision_id,))]
        out["orders"] = [dict(zip(["order_id", "decision_id", "code", "side", "px", "qty", "status", "recorded_at", "filled_at"], r))
                         for r in c.execute("select * from trade_order where decision_id=? order by order_id", (decision_id,))]
        return {"ok": True, **out}
    finally:
        c.close()


def replay(decision_id, as_of=None, at=None):
    """按认知时钟回放：只保留 recorded_at<=as_of 且当时未失效、世界时刻成立的事实。"""
    c = db()
    try:
        d = c.execute("select decision_at,world_at from decision where decision_id=?", (decision_id,)).fetchone()
        if d is None:
            return {"ok": False, "error": "no decision"}
        as_of = as_of or d[0]
        at = at or d[1]
        rows = c.execute("""select i.fact_id,i.role,i.weight,f.kind,f.subject,f.recorded_at,f.valid_from,f.valid_to,f.invalidated_at
                            from decision_input i join fact f on f.fact_id=i.fact_id
                            where i.decision_id=?
                              and f.recorded_at <= ?
                              and (f.invalidated_at is null or f.invalidated_at > ?)
                              and (f.valid_from is null or f.valid_from <= ?)
                              and (f.valid_to is null or f.valid_to > ?)""",
                         (decision_id, as_of, as_of, at, at)).fetchall()
        return {"ok": True, "decision_id": decision_id, "as_of": as_of, "at": at,
                "visible": [dict(zip(["fact_id", "role", "weight", "kind", "subject", "recorded_at", "valid_from", "valid_to", "invalidated_at"], r)) for r in rows]}
    finally:
        c.close()




def log_order(order_id, decision_id, code, side, px, qty, status="suggested", recorded_at=None, origin="paper"):
    c = db()
    try:
        c.execute("""INSERT OR IGNORE INTO trade_order(order_id,decision_id,code,side,px,qty,status,recorded_at,origin)
                     VALUES(?,?,?,?,?,?,?,?,?)""",
                  (order_id, decision_id, code, side, px, qty, status, recorded_at or now(), origin))
        c.commit()
        return {"ok": True, "order_id": order_id}
    finally:
        c.close()


def log_fill(fill_id, order_id, code, side, px, qty, filled_at=None, recorded_at=None, source=""):
    c = db()
    try:
        c.execute("""INSERT OR IGNORE INTO fill(fill_id,order_id,code,side,px,qty,filled_at,recorded_at,source)
                     VALUES(?,?,?,?,?,?,?,?,?)""",
                  (fill_id, order_id, code, side, px, qty, filled_at, recorded_at or now(), source))
        c.commit()
        return {"ok": True, "fill_id": fill_id}
    finally:
        c.close()

def add_review(decision_id, cause, note=""):
    c = db()
    try:
        c.execute("INSERT OR IGNORE INTO decision_review(decision_id,at,cause,note) VALUES(?,?,?,?)",
                  (decision_id, now(), cause, note[:1000]))
        c.commit()
        return {"ok": True, "decision_id": decision_id, "cause": cause}
    finally:
        c.close()


def score(skill=None, regime=None):
    """机械记分卡：按 skill/regime 统计决策数、suspect、违规、人工归因。"""
    c = db()
    try:
        q = """select d.skill,d.regime,count(*) n,sum(d.status='suspect') suspect,
                      sum(case when d.outcome_json is not null and d.outcome_json not in ('','{}') then 1 else 0 end) outcome_n
               from decision d where 1=1"""
        args = []
        if skill:
            q += " and d.skill=?"; args.append(skill)
        if regime:
            q += " and d.regime=?"; args.append(regime)
        q += " group by d.skill,d.regime order by n desc"
        rows = [dict(zip(["skill", "regime", "n", "suspect", "outcome_n"], r)) for r in c.execute(q, args)]
        causes = [dict(zip(["cause", "n"], r)) for r in c.execute(
            "select cause,count(*) from decision_review group by cause order by 2 desc")]
        return {"ok": True, "rows": rows, "causes": causes}
    finally:
        c.close()


def mark_pending(decision_id, reason=""):
    c = db()
    try:
        c.execute("INSERT OR IGNORE INTO pending_decision(decision_id,reason,created_at) VALUES(?,?,?)",
                  (decision_id, reason, now()))
        c.commit()
        return {"ok": True, "decision_id": decision_id}
    finally:
        c.close()


def resolve_pending(decision_id, note=""):
    c = db()
    try:
        c.execute("update pending_decision set resolved_at=?, reason=coalesce(reason,'')||? where decision_id=?",
                  (now(), (" | " + note) if note else "", decision_id))
        c.commit()
        return {"ok": True, "decision_id": decision_id}
    finally:
        c.close()

def review_queue(limit=50):
    c = db()
    try:
        rows = c.execute("""select d.decision_id,d.decision_at,d.skill,d.scope,d.action,d.status,
                                   count(v.id) as violations
                            from decision d left join ontology_violation v on v.decision_id=d.decision_id
                            where d.status='suspect' or exists(select 1 from pending_decision p where p.decision_id=d.decision_id and p.resolved_at is null)
                            group by d.decision_id order by violations desc,d.decision_at desc limit ?""", (limit,)).fetchall()
        return [dict(zip(["decision_id", "decision_at", "skill", "scope", "action", "status", "violations"], r)) for r in rows]
    finally:
        c.close()


def selftest():
    import tempfile
    global DB
    old = DB
    with tempfile.TemporaryDirectory() as td:
        DB = Path(td) / "ledger.db"
        f_ok = put_fact(kind="market_state", subject="002086", predicate="price", object="3.75",
                        valid_from="2026-11-06T09:30:00", valid_to="2026-11-06T09:31:00",
                        recorded_at="2026-11-06T09:30:05", source_id="test")
        f_future = put_fact(kind="signal", subject="002086", predicate="signal", object="S1",
                            recorded_at="2026-11-06T09:35:00", source_id="test")
        d = log_decision(decision_id="dec:test:1", decision_at="2026-11-06T09:31:00",
                         world_at="2026-11-06T09:30:30", skill="taoge", action="observe",
                         inputs=[{"fact_id": f_ok["fact_id"]}, {"fact_id": f_future["fact_id"]}])
        assert d["decision_id"] == "dec:test:1"
        assert why("dec:test:1")["violations"], "应报 future_fact"
        r = replay("dec:test:1", as_of="2026-11-06T09:31:00", at="2026-11-06T09:30:30")
        assert len(r["visible"]) == 1, r
        print("ledger selftest OK", why("dec:test:1")["status"], len(r["visible"]))
    DB = old


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--why")
    ap.add_argument("--replay")
    ap.add_argument("--queue", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    elif a.why:
        print(json.dumps(why(a.why), ensure_ascii=False, indent=1))
    elif a.replay:
        print(json.dumps(replay(a.replay), ensure_ascii=False, indent=1))
    elif a.queue:
        print(json.dumps(review_queue(), ensure_ascii=False, indent=1))
    else:
        ap.print_help()
