# -*- coding: utf-8 -*-
"""02/06时效：实时指数/情绪/盘口；夜间拓扑关系只读，不伪装成实时重算。"""
import gzip
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"


def seconds(t):
    h, m, s = (int(x) for x in t.split(":"))
    return h * 3600 + m * 60 + s


def latest_jsonl(path, at, predicate=None):
    if not path.exists():
        return None
    op = gzip.open if path.suffix == ".gz" else open
    last = None
    with op(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            t = r.get("t") or r.get("barTime", "")[11:19]
            if t and t <= at and (not predicate or predicate(r)):
                last = r
    return last


def current_book(code, day, at):
    sym = ("sh" if code.startswith(("6", "5", "11")) else "sz") + code
    for name in ("book_snap.jsonl", "book_snap.jsonl.gz"):
        r = latest_jsonl(MKT / day / name, at, lambda x: x.get("s") == sym and (x.get("p") or (x.get("b") and x["b"][0][0])))
        if r:
            return r
    return None


IDX = {"sh000001": "上证", "sz399001": "深成", "sz399006": "创业板",
       "sz399303": "国证2000", "sh000852": "中证1000"}


_IDX_CACHE = {}


def _index_rows(day):
    f = MKT / day / "index_snap.jsonl"
    if not f.exists():
        return []
    try:
        st = f.stat()
        key = (str(f), st.st_mtime_ns, st.st_size)
    except OSError:
        return []
    if key not in _IDX_CACHE:
        rows = []
        with f.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        _IDX_CACHE.clear()
        _IDX_CACHE[key] = rows
    return _IDX_CACHE[key]


def index_now(day, at):
    """主要指数 3 秒快照；每个指数取 t<=at 的最后一行（11/7 修：原 predicate 找 idx 字段，
    实际行是 s/p/pc，导致 live02.index 永远为空）。"""
    rows = {}
    for r in _index_rows(day):
        t = str(r.get("t") or "")
        s = str(r.get("s") or "")
        if not t or t > at or s not in IDX:
            continue
        if not r.get("p"):
            continue  # 盘前 p=0 的行不算
        rows[s] = r
    out = {}
    for s, r in rows.items():
        p, pc = float(r.get("p") or 0), float(r.get("pc") or 0)
        out[s] = {**r, "name": IDX.get(s, r.get("n")), "pct": round((p / pc - 1) * 100, 2) if pc else None}
    return out, (max((r.get("t") for r in rows.values()), default=None))


def live02(code, day, at):
    mood = latest_jsonl(MKT / day / "mood.jsonl", at)
    indices, idx_t = index_now(day, at)
    index = indices.get("sh000001") or {}
    book = current_book(code, day, at)
    return {"as_of": f"{day}T{at}", "mood": mood or {}, "index": index or {}, "indices": indices, "book": book or {},
            "freshness": {"mood_t": (mood or {}).get("t"), "index_t": idx_t, "book_t": (book or {}).get("t"),
                          "age_s": seconds(at) - seconds(book["t"]) if book else None,
                          "topology_relation": "previous_completed_day_precompute",
                          "realtime_membership_and_prices": True}}


if __name__ == "__main__":
    import sys
    print(json.dumps(live02(sys.argv[1], sys.argv[2], sys.argv[3]), ensure_ascii=False, indent=1))
