# -*- coding: utf-8 -*-
"""services/trade — 委托/成交/持仓（paper/实盘快照）。旧 paper 执行器在 legacy，不在这里。"""
from engine.runner import run


def settle(date=None, **kw):
    return run("python", "scripts/services/trade/dfcf/live_settle.py", ["--date", date] if date else [])


def reconcile_fills(date=None, **kw):
    return run("python", "scripts/services/trade/dfcf/reconcile_fills.py", ["--date", date] if date else [])


def holdings(**kw):
    return run("python", "scripts/services/trade/dfcf/holdings_ask.py")
