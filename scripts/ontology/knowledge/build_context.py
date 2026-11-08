# -*- coding: utf-8 -*-
"""build_context.py — context_snapshot 机械生成(11/4 用户批, 零 token)

为什么: context_snapshot 只在复盘入库时零星生成(全库 18 条), 靠口述不够; 市况/题材/个股状态都能从行情库机械算。
本脚本: 对当日 涨停票 + 持仓 + watch_seed 票, 调 dimensions.build → 写 context_snapshot(幂等 upsert)。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/ontology/knowledge/build_context.py --date 2026-11-04
"""
import argparse
import datetime as dt
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))
import dimensions as DM  # noqa: E402

DB = ROOT / "downloads" / "ontology" / "ontology.db"
LIVE = ROOT / "results" / "_live"


def md_subjects(day):
    """历史日没有 cls_pool 时，从 md 的「涨停分析」节取票（零 token；11/6 回填用）。"""
    f = next(iter(ROOT.glob(f"md/*/{day}.md")), None)
    if not f:
        return []
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    m = re.search(r"^## 涨停分析\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        return []
    return re.findall(r"(?<!\d)(\d{6})(?!\d)", m.group(1))


def limit_up_subjects(day):
    """最后兜底：当日日线收盘=涨停价的票。"""
    out = []
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not f.exists():
        return out
    for l in f.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        code = str(r.get("symbol") or "")[-6:]
        try:
            if r.get("limitUp") and float(r["close"]) >= float(r["limitUp"]) - 0.001 and float(r.get("volume") or 0) > 0:
                out.append(code)
        except (TypeError, ValueError):
            continue
    return out


def available_at(day):
    """这条情境真正可用的时刻（防未来函数）。

    历史回填时文件 mtime 是“回填当天”，不是原始可用时刻；如果 mtime 明显晚于 D+1 09:00，
    就退回“D+1 00:40（等 topology 完成）”这个保守值，不用回填时间冒充当时可见。
    """
    base = dt.datetime.fromisoformat(f"{day}T15:00:00")
    cand = [base]
    for name in ("kline_day.jsonl", "mood.jsonl", "topology.jsonl", "auction_live_open.json"):
        p = ROOT / "downloads" / "market" / day / name
        if p.exists():
            m = dt.datetime.fromtimestamp(p.stat().st_mtime)
            if m <= base + dt.timedelta(days=1, hours=9):
                cand.append(m)
    p = LIVE / day / "watch_seed.json"
    if p.exists():
        m = dt.datetime.fromtimestamp(p.stat().st_mtime)
        if m <= base + dt.timedelta(days=1, hours=9):
            cand.append(m)
    if len(cand) == 1:
        return (base + dt.timedelta(days=1)).replace(hour=0, minute=40, second=0).isoformat(timespec="seconds")
    return max(cand).isoformat(timespec="seconds")


def subjects(day):
    """当日要建情境的票: 涨停池 + 持仓 + watch_seed；历史日退回 md 涨停分析 / 日线涨停。"""
    out = []
    f = ROOT / "downloads" / "cls_pool" / day / "up_pool.json"
    if f.exists():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            out += [str(r.get("secu_code") or "")[2:] for r in d.get("data") or []]
        except (OSError, ValueError):
            pass
    else:
        out += md_subjects(day)
    w = LIVE / day / "watch_seed.json"
    if w.exists():
        try:
            s = json.loads(w.read_text(encoding="utf-8"))
            out += [str(x.get("code")) for x in s.get("seed") or [] if x.get("code")]
        except (OSError, ValueError):
            pass
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "paperline"))
        import pack
        pack.LIVE_EXCLUDE = set()
        rs = pack.real_start(day)
        out += list((rs or {}).get("positions") or {})
    except Exception:   # noqa: BLE001
        pass
    codes = list(dict.fromkeys(c for c in out if c.isdigit() and len(c) == 6))
    return codes or list(dict.fromkeys(limit_up_subjects(day)))


def day_bar(day, code):
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not f.exists():
        return {}
    sym = ("sh" if code.startswith(("6", "5", "11")) else "sz") + code
    for l in f.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("symbol") == sym:
            return {k: r.get(k) for k in ("symbol", "tradeDate", "open", "high", "low", "close", "preClose", "volume", "amount", "turnoverRate", "limitUp")}
    return {}


def build_day(conn, day, dry=False):
    codes = subjects(day)
    if not codes:
        print(f"{day}: 无票可建情境")
        return 0
    avail = available_at(day)
    n = 0
    for c in codes:
        try:
            dims, feats = DM.build(day, c)
        except Exception:   # noqa: BLE001
            continue
        ctx = {
            "context_id": f"ctx:{day}:{c}",
            "subject": c,
            # as_of = 这条情境真正信息齐全的时刻（可能晚于 D 15:00；例如 topology 次日 00:39 才重建）。
            # 不能写 D 15:00 再让 available_at 晚于 as_of —— schema 不允许，语义上也是假装当天就有。
            "as_of": avail,
            "available_at": avail,
            "valid_from": f"{day}T09:30:00",
            "valid_to": None,
            "valid_precision": "minute",
            "recorded_at": avail,
            "market": {"cycle": dims.get("cycle_stage"), **(feats.get("market") or {})},
            "theme": {"zibei": dims.get("zibei") or {}, "tags": feats.get("tags") or [], "features": feats.get("theme") or {}},
            "instrument": {"code": c, "day": day_bar(day, c), "trend": feats.get("trend") or {}},
            "dimensions": dims,
            "evidence": [f"day:{day}", f"mood:{day}", f"topology:{day}", f"watch:{day}", f"auction:{day}"],
        }
        if dry:
            n += 1
            continue
        conn.execute("INSERT OR REPLACE INTO context_snapshot(context_id,subject,as_of,available_at,valid_from,valid_to,valid_precision,recorded_at,invalidated_at,market,theme,instrument,dimensions,evidence) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (ctx["context_id"], ctx["subject"], ctx["as_of"], ctx["available_at"],
                      ctx["valid_from"], ctx["valid_to"], ctx["valid_precision"], ctx["recorded_at"], None,
                      json.dumps(ctx["market"], ensure_ascii=False), json.dumps(ctx["theme"], ensure_ascii=False),
                      json.dumps(ctx["instrument"], ensure_ascii=False), json.dumps(ctx["dimensions"], ensure_ascii=False),
                      json.dumps(ctx["evidence"], ensure_ascii=False)))
        n += 1
    print(f"{day}: context_snapshot 生成 {n} 只{' (dry)' if dry else ''}")
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--from", dest="from_", help="回填起始日(含)")
    ap.add_argument("--to", help="回填结束日(含)")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if not DB.exists():
        print(f"没有 {DB}, 先跑 ontology/build.py")
        return 1
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS context_snapshot(
        context_id TEXT PRIMARY KEY, subject TEXT, as_of TEXT, available_at TEXT,
        valid_from TEXT, valid_to TEXT, valid_precision TEXT, recorded_at TEXT, invalidated_at TEXT,
        market TEXT, theme TEXT, instrument TEXT, dimensions TEXT, evidence TEXT)""")
    cols = {r[1] for r in conn.execute("pragma table_info(context_snapshot)")}
    for col in ("valid_from", "valid_to", "valid_precision", "recorded_at", "invalidated_at"):
        if col not in cols:
            conn.execute(f"alter table context_snapshot add column {col} text")
    days = []
    if a.from_:
        to = a.to or dt.date.today().isoformat()
        days = sorted(d.name for d in (ROOT / "downloads" / "market").glob("20*")
                      if d.is_dir() and a.from_ <= d.name <= to and (d / "kline_day.jsonl").exists())
    elif a.date:
        days = [a.date]
    else:
        ap.error("需要 --date 或 --from/--to")
    total = 0
    for day in days:
        total += build_day(conn, day, a.dry)
    if not a.dry:
        conn.commit()
    conn.close()
    print(f"合计 {len(days)} 天 / {total} 只{' (dry)' if a.dry else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
