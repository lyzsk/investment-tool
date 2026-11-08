# -*- coding: utf-8 -*-
"""services/live — 盘中信号/聚焦卡/盯盘池/咨询（决策域）。"""
from engine.runner import run


def decide(kind, date=None, skill=None, code=None, question=None, stage="slow", execute=False, **kw):
    if kind == "focus":
        return run("python", "scripts/services/liveline/internal/premarket_focus.py", ["--date", date] if date else [])
    if kind == "consult":
        if not (skill and code and question):
            return {"ok": False, "error": "consult 需要 skill/code/question"}
        args = ["--skill", skill, "--code", code, "--question", question, "--stage", stage]
        if date:
            args += ["--date", date]
        if execute:
            args += ["--execute"]
        return run("python", "scripts/services/liveline/runtime/mentor_consult.py", args, timeout=1800)
    return {"ok": False, "error": f"live.decide 未支持 kind={kind}"}


def signal(kind="replay", date=None, **kw):
    if kind == "replay":
        return run("python", "scripts/services/liveline/internal/signals.py", ["--replay", date] if date else ["--replay"], timeout=1800)
    return {"ok": False, "error": f"live.signal 未支持 kind={kind}"}
