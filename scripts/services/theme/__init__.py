# -*- coding: utf-8 -*-
"""services/theme — 题材/板块/概念/拓扑展示。"""
from engine.runner import run


def build(date=None, **kw):
    return run("python", "scripts/ontology/knowledge/theme_tree.py", ["--build", "--date", date] if date else ["--build"])


def board(date=None, brief=False, **kw):
    args = ["--date", date] if date else []
    args.append("--brief" if brief else "--json")
    return run("python", "scripts/ontology/knowledge/theme_board.py", args)
