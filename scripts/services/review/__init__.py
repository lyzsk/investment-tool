# -*- coding: utf-8 -*-
"""services/review — 复盘/核销/核对卡/对账。"""
from engine.review import score as SC
from engine.runner import run


def score(source=None, kind=None, context=None, **kw):
    if source and kind:
        return {"ok": True, **SC.score(source, kind, context)}
    return {"ok": True, **SC.summary()}


def plan(date=None, **kw):
    return run("python", "scripts/services/liveline/internal/plan_review.py", ["--date", date] if date else [])


def deviation(date=None, **kw):
    return run("python", "scripts/services/liveline/internal/deviation_review.py", ["--date", date] if date else [])


def cards(action="build", date=None, **kw):
    if action not in ("build", "push", "watch", "digest"):
        return {"ok": False, "error": f"未知卡片动作 {action}"}
    return run("python", "scripts/services/review/internal/mentor_cards.py", [action, "--date", date] if date else [action], timeout=1800)


def health(batch=None, latest=None, **kw):
    args = ["--batch", batch] if batch else (["--latest", latest] if latest else [])
    return run("python", "scripts/engine/review/health/reconcile_push.py", args)


def kline_score(**kw):
    return run("python", "scripts/services/kline/internal/kline_score.py")

def decision_why(decision_id, **kw):
    from ontology import ledger as DL
    return DL.why(decision_id)


def decision_replay(decision_id, as_of=None, at=None, **kw):
    from ontology import ledger as DL
    return DL.replay(decision_id, as_of=as_of, at=at)


def decision_queue(limit=50, **kw):
    from ontology import ledger as DL
    return {"ok": True, "items": DL.review_queue(int(limit))}

def decision_attribute(decision_id, cause, note="", **kw):
    from ontology import ledger as DL
    return DL.add_review(decision_id, cause, note)


def decision_score(skill=None, regime=None, **kw):
    from ontology import ledger as DL
    return DL.score(skill=skill, regime=regime)
