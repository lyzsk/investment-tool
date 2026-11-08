# -*- coding: utf-8 -*-
"""utils/paths.py — 项目路径唯一来源（11/7 架构层）。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
CONFIG = SCRIPTS / "config"
DOWNLOADS = ROOT / "downloads"
MARKET = DOWNLOADS / "market"
RESULTS = ROOT / "results"
LIVE = RESULTS / "_live"
FORECAST = RESULTS / "forecast"
DOCS = ROOT / "docs"
ARCH = DOCS / "architecture"
