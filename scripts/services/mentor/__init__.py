# -*- coding: utf-8 -*-
"""services/mentor — 导师/账本/样本业务域。"""
from engine.runner import run


def collect(ledger, full=False, **kw):
    args = ["--ledger", ledger] + (["--full"] if full else [])
    return run("node", "scripts/services/mentor/tzzb/fetch_tzzb.mjs", args)


def query(kind="similar", date=None, code=None, ledger=None, **kw):
    if kind == "similar":
        if not (date and code and ledger):
            return {"ok": False, "error": "similar 需要 date/code/ledger"}
        return run("python", "scripts/services/mentor/internal/similar.py", [date, code, ledger])
    if kind == "fingerprint":
        return run("python", "scripts/services/mentor/tzzb/mentor_fingerprint.py", ["--ledger", ledger] if ledger else ["--all"])
    return {"ok": False, "error": f"mentor.query 未支持 kind={kind}"}


def build(kind="samples", ledger=None, **kw):
    if kind == "samples":
        return run("python", "scripts/services/mentor/internal/samples_build.py", ["--ledger", ledger] if ledger else [])
    if kind == "cases":
        return run("python", "scripts/services/mentor/tzzb/gen_tzzb_cases.py", ["--all"])
    if kind == "profile":
        return run("python", "scripts/services/mentor/tzzb/gen_tzzb_profile.py", ["--ledger", ledger] if ledger else [])
    return {"ok": False, "error": f"mentor.build 未支持 kind={kind}"}

def leg_verify(date=None, ledger=None, since="2025-09-25", **kw):
    """11/10 用户令：买入腿 T+1 验证——选手买入后，T+1 能不能卖获利。"""
    args = ["--since", since]
    if date:
        args += ["--date", date]
    if ledger:
        args += ["--ledger", ledger]
    args.append("--json")
    return run("python", "scripts/services/mentor/internal/leg_verify.py", args)

