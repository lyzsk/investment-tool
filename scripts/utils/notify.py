# -*- coding: utf-8 -*-
"""utils/notify.py — 微信统一出口（薄封装 scripts/utils/hermes/wx_send.py）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def send(text, src="utils", raw=False, **kw):
    sys.path.insert(0, str(ROOT / "scripts" / "utils" / "hermes"))
    import wx_send
    return wx_send.send(text, src=src, raw=raw, **kw)


def quota():
    sys.path.insert(0, str(ROOT / "scripts" / "utils" / "hermes"))
    import wx_send
    return wx_send.quota()
