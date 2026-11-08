# -*- coding: utf-8 -*-
"""services/document — 文档/新闻/视频业务域（cls / 发哥 / B站 / md）。"""
import sys
from pathlib import Path

from engine.runner import run

ROOT = Path(__file__).resolve().parents[3]


def collect(kind, date=None, url=None, up=None, n=1, image=None, typ="wp", **kw):
    if kind == "cls_pool":
        return run("node", "scripts/services/document/cls/fetch_cls_pool.mjs")
    if kind == "cls_zaobao":
        if not url:
            return {"ok": False, "error": "cls_zaobao 需要 url"}
        return run("node", "scripts/services/document/cls/fetch_cls_zaobao.mjs", ["--url", url, "--write"])
    if kind == "bilibili_discover":
        return run("node", "scripts/services/document/bilibili/fetch_bilibili.mjs", ["--list"])
    if kind == "bilibili_backfill":
        args = ["--per-up", str(n)]
        if up:
            args += ["--ups", up]
        return run("python", "scripts/services/document/bilibili_backfill/manual_backfill.py", args, timeout=3600)
    if kind == "ocr":
        if not image:
            return {"ok": False, "error": "ocr 需要 image"}
        return run("python", "scripts/services/document/cls/cls_image_ocr.py", [image, "--type", typ])
    return {"ok": False, "error": f"document.collect 未支持 kind={kind}"}


def build(kind, date=None, **kw):
    if kind == "distill_pack":
        return run("python", "scripts/services/document/md/build_distill_pack.py", ["--date", date] if date else [])
    if kind == "zaobao":
        return run("python", "scripts/services/document/cls/distill_cls_zaobao.py", ["--date", date] if date else [])
    return {"ok": False, "error": f"document.build 未支持 kind={kind}"}


def backfill_status():
    """B站历史补跑进度（读 bilibili_video，只读）。"""
    sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"))
    import manual_backfill as mb
    c = mb.db().cursor()
    try:
        c.execute("select origin,status,count(*) from bilibili_video where is_deleted=0 group by origin,status")
        return {"ok": True, "rows": c.fetchall()}
    finally:
        c.close()
