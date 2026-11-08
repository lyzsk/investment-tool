# -*- coding: utf-8 -*-
"""services/lhb — 龙虎榜/席位业务域。"""
from engine.runner import run


def collect(date=None, backfill=False, **kw):
    if backfill:
        args = ["--from", kw.get("from", "2025-01-07"), "--to", date or kw.get("to", "")]
        return run("node", "scripts/services/lhb/internal/backfill_lhb.mjs", [a for a in args if a])
    args = ["--date", date, "--write"] if date else []
    return run("node", "scripts/services/lhb/internal/fetch_lhb.mjs", args)


def query(kind="list", date=None, code=None, **kw):
    if kind == "seat":
        return run("python", "scripts/services/lhb/internal/seat_profile.py", [date, code] if date and code else [])
    return {"ok": False, "error": f"lhb.query 未支持 kind={kind}"}
