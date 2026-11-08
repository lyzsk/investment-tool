# -*- coding: utf-8 -*-
"""services/kline — 用户 K 线截图/形状/预测/核销。"""
from engine.runner import run


def inbox(**kw):
    return run("python", "scripts/services/kline/internal/kline_inbox.py", ["--all"], timeout=1800)


def score(**kw):
    return run("python", "scripts/services/kline/internal/kline_score.py")


def shapes(**kw):
    return run("python", "scripts/services/kline/internal/shape_topology.py")
