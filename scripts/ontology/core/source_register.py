# -*- coding: utf-8 -*-
"""source_register.py — 当日数据源登记进 ontology.db.source_manifest（11/6 TODO E；零 token）

为什么要: source_manifest 原来只有 watch/day/auction/mood/topology/consult 11 条，绝大多数采集没有血缘，
坏数据无法定位到批次。本脚本把当日关键来源统一登记：market 文件 / 行情 / 龙虎榜 / 财联社 / 发哥 / tzzb / md / 咨询。
口径：
  - 单文件：sha1 = 文件内容 sha1；source_time = 文件 mtime。
  - 目录型（lhb/cls）：sha1 = 目录内 (文件名:大小) 排序后的 sha1（不是内容哈希，parser_version=register-dir-v1）。
  - 每次 upsert，不删除历史；同一 source_id 覆盖为最新。
用法：
  python scripts/ontology/core/source_register.py --date 2026-11-06
  python scripts/ontology/core/source_register.py --from 2026-10-09 --to 2026-11-06
"""
import argparse
import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "downloads" / "ontology" / "ontology.db"

MARKET_FILES = (
    "security_master.jsonl", "kline_day.jsonl", "kline_minute.jsonl", "kline_minute_live.jsonl",
    "kline_5m_live.jsonl", "book_snap.jsonl.gz", "book_snap.jsonl",
    "call_auction_open.jsonl", "call_auction_close.jsonl", "call_auction_open_raw.jsonl", "call_auction_close_raw.jsonl",
    "auction_live_open.json", "auction_live_close.json", "mood.jsonl", "topology.jsonl", "panel_minute.jsonl",
    "tick_flow.jsonl", "index_snap.jsonl", "indicators.jsonl", "adjustment_factor.jsonl", "open15_minute.jsonl",
    "signal_params.json", "premarket_global.json", "global_kline.jsonl", "global_security.jsonl",
)
LIVE_FILES = ("signals.jsonl", "expect.json", "watch_seed.json", "premarket_focus.json", "theme_board.json", "mentor_candidates.json")


def sha1_file(p):
    h = hashlib.sha1()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def sha1_dir(p):
    h = hashlib.sha1()
    for f in sorted(x for x in p.iterdir() if x.is_file()):
        h.update(f"{f.name}:{f.stat().st_size}\n".encode("utf-8"))
    return h.hexdigest()


def put(con, sid, typ, p, quality="ok", note="", parser="register-v1", sha=None, st=None):
    now = dt.datetime.now().isoformat(timespec="seconds")
    if not p.exists():
        con.execute("insert or replace into source_manifest values (?,?,?,?,?,?,?,?,?)",
                    (sid, typ, str(p), None, None, now, parser, "missing", note or "文件不存在"))
        return 0
    if st is None:
        st = dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
    if sha is None:
        sha = sha1_dir(p) if p.is_dir() else sha1_file(p)
    if p.is_dir() and not parser.startswith("register-dir"):
        parser = "register-dir-v1"
    con.execute("insert or replace into source_manifest values (?,?,?,?,?,?,?,?,?)",
                (sid, typ, str(p), sha, st, now, parser, quality, note))
    return 1


def register_day(con, D):
    n = 0
    market = ROOT / "downloads" / "market" / D
    core = {"security_master.jsonl", "kline_day.jsonl", "book_snap.jsonl.gz"}
    for name in MARKET_FILES:
        typ = name.split(".")[0]
        p = market / name
        if p.exists() or name in core:   # 非核心文件缺失不登记，防 book_snap.jsonl 这种“压缩后必缺”的噪音
            n += put(con, f"{typ}:{D}", typ, p)
    live = ROOT / "results" / "_live" / D
    for name in LIVE_FILES:
        typ = "live:" + name.split(".")[0]
        p = live / name
        if p.exists() or name in ("signals.jsonl", "expect.json"):
            n += put(con, f"{typ}:{D}", typ, p)
    md = next(iter(ROOT.glob(f"md/*/{D}.md")), None)
    if md:
        n += put(con, f"md:{D}", "md", md)
    lhb = ROOT / "downloads" / "lhb" / D.replace("-", ".")
    if lhb.exists():
        n += put(con, f"lhb:{D}", "lhb", lhb, note=f"files={sum(1 for _ in lhb.glob('detail_*.json'))}")
    cls = ROOT / "downloads" / "cls" / D.replace("-", ".")
    if cls.exists():
        n += put(con, f"cls:{D}", "cls", cls, note=f"images={sum(1 for _ in cls.glob('*.jpg'))}")
    fage = ROOT / "downloads" / "wechat" / "fage" / D
    if fage.exists():
        n += put(con, f"fage:{D}", "fage", fage)
    # tzzb: 每个账本当天更新的最新 change_bs 文件（取 mtime 在 D 当天或之后最近的一份）
    try:
        ledgers = json.loads((ROOT / "scripts" / "services" / "mentor" / "tzzb" / "tzzb_ledgers.json").read_text(encoding="utf-8"))
        for x in ledgers:
            led = x.get("ledger")
            if not led:
                continue
            fs = sorted((ROOT / "downloads" / "tzzb" / led).glob("change_bs_*.json"))
            fs = [f for f in fs if dt.datetime.fromtimestamp(f.stat().st_mtime).date().isoformat() >= D]
            if fs:
                n += put(con, f"tzzb:{D}:{led}", "tzzb", fs[-1])
    except (OSError, ValueError, TypeError):
        pass
    # consult: 当日每个 skill 的终裁
    for f in sorted((live / "consult").glob("*/*/slow06.json")):
        skill = f.parent.parent.name
        n += put(con, f"consult:{D}:{skill}", "mentor_consult", f)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--from", dest="from_")
    ap.add_argument("--to")
    a = ap.parse_args()
    con = sqlite3.connect(DB)
    con.execute("""create table if not exists source_manifest(
        source_id text primary key, type text, uri text, sha1 text, source_time text,
        ingest_time text, parser_version text, quality_status text, error text)""")
    if a.from_:
        to = a.to or dt.date.today().isoformat()
        days = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*")
                      if p.is_dir() and a.from_ <= p.name <= to)
    elif a.date:
        days = [a.date]
    else:
        ap.error("需要 --date 或 --from/--to")
    total = 0
    for D in days:
        n = register_day(con, D)
        total += n
        print(f"{D}: 登记 {n} 个来源")
    con.commit()
    cnt = con.execute("select count(*), sum(quality_status='ok') from source_manifest").fetchone()
    con.close()
    print(f"source_manifest 合计 {cnt[0]} 条（ok {cnt[1]}）；本次 {len(days)} 天 / {total} 条")


if __name__ == "__main__":
    main()
