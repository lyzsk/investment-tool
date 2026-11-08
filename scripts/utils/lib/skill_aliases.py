# -*- coding: utf-8 -*-
"""skill_aliases.py — 完整 skill ID 与历史账本/数据 ID 的显式映射（2026-11-07 用户令）

skills/ 与 .claude/skills/ 使用完整拼音；历史 DB 的 ledger 字段仍保留原值，不能裸改业务库。
新代码用完整 ID；需要读旧账本/旧记录时调用 ledger_id()。
"""
ALIASES = {
    "a658zhenghaolantian": "a658",
    "lianghuaxiaohaoshiyan": "lianghuaxiaohao",
    "bianxuebenlingbianshijian": "bianbenling",
    "hanxiao96998": "hanxiao",
    "meiyuelu111hao": "meiyuelu",
}
CANONICAL = {v: k for k, v in ALIASES.items()}


def skill_id(value):
    """旧/新输入都归一到完整 skill ID。"""
    s = str(value or "")
    return CANONICAL.get(s, s)


def ledger_id(value):
    """完整/旧 ID 都可读历史账本；返回数据库原 ledger 值。"""
    s = str(value or "")
    return ALIASES.get(s, s)
