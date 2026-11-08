# -*- coding: utf-8 -*-
"""ontology — 语义层门面：实体/关系/as-of/血缘（11/7 架构层）。

底层暂用现有 scripts/ontology/core、scripts/ontology/knowledge；后续把实体/边物理搬进来。
"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "downloads" / "ontology" / "ontology.db"


def query(kind="events", code=None, date=None, **kw):
    """查事件本体：events <code> <date> / like <eid> [tags]（调旧 query.py）。"""
    from engine.runner import run
    args = [kind] + ([code] if code else []) + ([date] if date else [])
    return run("python", "scripts/ontology/core/query.py", args)


def theme_of(code, day=None):
    """按代码查题材树（方向/大簇/子簇/来源）。"""
    sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))
    import theme_tree as TT
    return TT.of(code, day)


def lineage(source_id=None, limit=50):
    """血缘：source_manifest 查询（11/6 建）。"""
    if not DB.exists():
        return []
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        if source_id:
            rows = c.execute("select source_id,type,uri,source_time,quality_status from source_manifest where source_id like ? limit ?",
                             (f"%{source_id}%", limit)).fetchall()
        else:
            rows = c.execute("select source_id,type,uri,source_time,quality_status from source_manifest order by ingest_time desc limit ?",
                             (limit,)).fetchall()
        return [{"source_id": r[0], "type": r[1], "uri": r[2], "source_time": r[3], "quality": r[4]} for r in rows]
    finally:
        c.close()


def context(subject, at, purpose="live", budget="small"):
    """统一情境包（as-of 过滤在 context_pack 内）。"""
    sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))
    from store import KnowledgeStore
    from context_pack import get_context_pack
    store = KnowledgeStore(DB)
    try:
        return get_context_pack(store, subject, at, purpose=purpose, budget=budget)
    finally:
        store.close()
