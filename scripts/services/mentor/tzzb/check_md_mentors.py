# -*- coding: utf-8 -*-
"""check md 的 tzzb 导师白名单；只控制 sum+distill，不删除样例或限制其他机械维护。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
from skill_aliases import skill_id  # noqa: E402

CONFIG = Path(__file__).with_name("check_md_mentors.json")


def states():
    return json.loads(CONFIG.read_text(encoding="utf-8"))["mentors"]


def enabled_ids():
    # 白名单文件仍是历史 ledger id；同时给完整 skill ID，避免改名后漏掉每日蒸馏
    old = {mid for mid, rec in states().items() if rec.get("state") == "on"}
    return old | {skill_id(x) for x in old}


def filter_enabled(ledgers):
    enabled = enabled_ids()
    return [rec for rec in ledgers if rec.get("ledger") in enabled]
