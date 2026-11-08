# -*- coding: utf-8 -*-
"""world_snapshot.py — 同一 as_of 世界快照（P0，零 token；2026-11-07 用户批）

问题：同一份 pack 里 02 用 T-1 收盘（涨停 85/涨 4506）、01 用 09:35 3 秒快照、live02 用
09:41 mood；三个时间三个源，模型无法判断“现在”。本模块把决策输入切成两层：

  memory : T-1 及更早，完整、不可变，带 available_at；是记忆/纪律/打法，不是现在。
  now    : T 日 <= as_of 的实时层；每个值带 t / source / age_s / stale。

规则：
  - 追加日志（book_snap/index_snap/mood/signals/auction）只取 t <= as_of 的行；
  - kline_minute_live 只取 barTime <= as_of（bar 在其标签时刻已走完）；
  - 没有 live 分钟线时由 book_snap 现合成，标 quality=synth，不冒充“1分钟线”；
  - 盘后 kline_minute（MySQL/15:44）盘中一律不用；
  - snapshot_id = 规范化 JSON 的 sha1；落盘 results/_live/<day>/world/，回放只认它。

用法：
  from world_snapshot import snapshot
  w = snapshot(day, at, code, store, knowledge=pack)   # knowledge 可选，复用 context_pack
  w["now"]["book"], w["now"]["minute"], w["now"]["signals"], w["memory"]["market"]
"""
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"
LIVE = ROOT / "results" / "_live"

sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "runtime"))
sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))
import available_at as AV  # noqa: E402
from freshness import latest_jsonl, index_now  # noqa: E402


def _sec(t):
    try:
        h, m, s = (int(x) for x in str(t)[:8].split(":"))
        return h * 3600 + m * 60 + s
    except (TypeError, ValueError):
        return None


def _sym(code):
    return ("sh" if str(code).startswith(("6", "5", "11")) else "sz") + str(code)


def _rows(path):
    """逐行读 jsonl；.gz 也认；坏行跳过。"""
    p = Path(path)
    if not p.exists():
        return
    op = gzip.open if p.suffix == ".gz" else open
    with op(p, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def _file_meta(path):
    p = Path(path)
    try:
        st = p.stat()
        return {"path": str(p.relative_to(ROOT)), "mtime": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                "size": st.st_size}
    except OSError:
        return {"path": str(p), "mtime": None, "size": 0}


_BOOK_CACHE = {}


def latest_for_symbol(code, day, at, name="book_snap"):
    """3 秒盘口：只取 s=code 且 t<=at 的最后一行（append 日志按行 t 过滤）。
    按 (文件 mtime,size,code) 缓存该票的行，回放 60 个时点不重复扫 77MB。"""
    p = MKT / day / f"{name}.jsonl"
    if not p.exists():
        p = MKT / day / f"{name}.jsonl.gz"
    if not p.exists():
        return None
    sym = _sym(code)
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size, sym)
    except OSError:
        key = None
    if key and key in _BOOK_CACHE:
        times, rows = _BOOK_CACHE[key]
    else:
        times, rows = [], []
        for r in _rows(p):
            if r.get("s") != sym and r.get("symbol") != sym:
                continue
            t = str(r.get("t") or r.get("barTime", "")[11:19])
            if not t:
                continue
            times.append(t)
            rows.append(r)
        order = sorted(range(len(times)), key=lambda i: times[i])
        times = [times[i] for i in order]
        rows = [rows[i] for i in order]
        if key:
            _BOOK_CACHE.clear()
            _BOOK_CACHE[key] = (times, rows)
    import bisect
    i = bisect.bisect_right(times, at) - 1
    return rows[i] if i >= 0 else None


def _bar_label(t):
    """快照时刻 -> 分钟 bar 标签；口径同 minute_live.py。"""
    hm = str(t)[:5]
    if "09:25" <= hm < "09:30":
        return "09:30"
    if "09:30" <= hm < "11:30" or "13:00" <= hm < "15:00":
        m = int(hm[:2]) * 60 + int(hm[3:]) + 1
        return f"{m // 60:02d}:{m % 60:02d}"
    if hm == "11:30":
        return "11:30"
    if hm == "15:00":
        return "15:00"
    return None


def _bars_from_book(code, day, at):
    """没有 live 分钟线：由 3 秒盘口现合成（同 chain_steps 口径）。"""
    p = MKT / day / "book_snap.jsonl"
    if not p.exists():
        p = MKT / day / "book_snap.jsonl.gz"
    if not p.exists():
        return []
    sym, bars = _sym(code), {}
    for r in _rows(p):
        if r.get("s") != sym:
            continue
        t = str(r.get("t") or "")
        if not t or t > at or t < "09:30:00":
            continue
        lb = _bar_label(t)
        if not lb:
            continue
        px = float(r.get("p") or 0)
        if not px:
            continue
        avg = (r.get("a") / r.get("v")) if r.get("v") and r.get("a") else None
        if avg and not (0.5 < avg / px < 2):
            avg = avg / 100 if 0.5 < avg / 100 / px < 2 else None
        b = bars.get(lb)
        if b is None:
            bars[lb] = {"barTime": f"{day}T{lb}:00", "open": px, "high": px, "low": px, "close": px,
                        "avgPrice": avg or px, "volume": 0}
        else:
            b["high"], b["low"], b["close"] = max(b["high"], px), min(b["low"], px), px
            if avg:
                b["avgPrice"] = avg
    return [bars[k] for k in sorted(bars)]


_MIN_CACHE = {}


def _minute_index(day):
    """按 (path, mtime, size) 缓存当日 1m 文件 → {symbol: [bars]}；样本卡批量构建时不重复读 15MB。"""
    p = MKT / day / "kline_minute_live.jsonl"
    if not p.exists():
        return {}
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    hit = _MIN_CACHE.get(key)
    if hit is not None:
        return hit
    out = {}
    for r in _rows(p):
        out.setdefault(str(r.get("symbol") or ""), []).append(r)
    for v in out.values():
        v.sort(key=lambda x: str(x.get("barTime") or ""))
    _MIN_CACHE.clear()
    _MIN_CACHE[key] = out
    return out


def minute_bars(code, day, at, keep=8):
    """as-of 分钟线：优先 live 文件，缺失时由 book_snap 合成并标 quality。"""
    p = MKT / day / "kline_minute_live.jsonl"
    sym = _sym(code)
    bars = []
    if p.exists():
        for r in _minute_index(day).get(sym, []):
            bt = str(r.get("barTime") or "")
            if bt[11:19] <= at:
                bars.append(r)
        if bars:
            bars.sort(key=lambda x: x.get("barTime", ""))
            return {"bars": bars[-keep:], "last_bar": bars[-1].get("barTime", "")[11:16],
                    "last_close": bars[-1].get("close"), "avg": bars[-1].get("avgPrice"),
                    "high": max(float(x.get("high") or 0) for x in bars),
                    "low": min(float(x.get("low") or 0) for x in bars),
                    "count": len(bars), "quality": "live", "source": str(p.relative_to(ROOT))}
    bars = _bars_from_book(code, day, at)
    if not bars:
        return {"bars": [], "count": 0, "quality": "missing", "source": "book_snap"}
    return {"bars": bars[-keep:], "last_bar": bars[-1]["barTime"][11:16], "last_close": bars[-1].get("close"),
            "avg": bars[-1].get("avgPrice"), "high": max(float(x.get("high") or 0) for x in bars),
            "low": min(float(x.get("low") or 0) for x in bars), "count": len(bars),
            "quality": "synth", "source": "book_snap"}


_SIG_CACHE = {}


def _signal_index(day):
    p = LIVE / day / "signals.jsonl"
    if not p.exists():
        return []
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        return []
    if key not in _SIG_CACHE:
        rows = list(_rows(p))
        rows.sort(key=lambda x: str(x.get("t") or ""))
        _SIG_CACHE.clear()
        _SIG_CACHE[key] = rows
    return _SIG_CACHE[key]


def signal_rows(day, at, code=None):
    out = []
    for r in _signal_index(day):
        t = str(r.get("t") or "")
        if not t or t > at:
            continue
        if code is not None and str(r.get("code")) != str(code):
            continue
        out.append(r)
    return out


def signals_now(day, at, code=None, limit=40):
    rows = signal_rows(day, at, code)
    by_type = {}
    for r in rows:
        s = str(r.get("sig") or "")
        by_type[s] = by_type.get(s, 0) + 1
    subject = [{k: r.get(k) for k in ("t", "sig", "sig_name", "px", "detail")}
               for r in rows[-limit:]] if code else []
    market_rows = signal_rows(day, at, None)
    mkt_type = {}
    top = {}
    for r in market_rows:
        s = str(r.get("sig") or "")
        mkt_type[s] = mkt_type.get(s, 0) + 1
        c = str(r.get("code") or "")
        if c:
            top[c] = top.get(c, 0) + 1
    top5 = sorted(top.items(), key=lambda x: -x[1])[:5]
    return {"as_of": f"{day}T{at}", "source": str((LIVE / day / "signals.jsonl").relative_to(ROOT)),
            "subject": subject, "subject_count": len(rows), "subject_by_type": by_type,
            "market": {"count": len(market_rows), "by_type": dict(sorted(mkt_type.items(), key=lambda x: -x[1])),
                       "top_codes": top5}, "quality": "live" if (LIVE / day / "signals.jsonl").exists() else "missing"}


def _parts(why):
    return [x for x in re.split(r"[+＋、/,，;；\s]+", str(why or "")) if x]


PANEL_GROUPS = {
    "a_share": {"SH", "SZ", "CYB", "GZ2000", "KC50", "HS300"},
    "asia": {"NKY", "KOSPI", "HSTECH"},
    "futures": {"A50", "NQ"},
    "other": {"NDQETF"},
}


def panel_now(day, at):
    """panel_minute：A股指数/日韩/恒生科技/A50/小纳指，取每个 k <=at 的最后一行。"""
    f = MKT / day / "panel_minute.jsonl"
    if not f.exists():
        return {"t": None, "source": "panel_minute.jsonl", "quality": "missing", "groups": {}}
    last, ago = {}, {}
    hm = str(at)[:5]
    t30 = None
    try:
        t30 = (dt.datetime.strptime(hm, "%H:%M") - dt.timedelta(minutes=30)).strftime("%H:%M")
    except ValueError:
        pass
    for r in _rows(f):
        if not str(r.get("ts") or "").startswith(day):
            continue
        t = str(r.get("t") or "")[:5]
        if not t or t > hm or r.get("p") is None:
            continue
        k = str(r.get("k") or "")
        last[k] = r
        if t30 and t <= t30:
            ago[k] = r
    groups = {g: {} for g in PANEL_GROUPS}
    for k, r in last.items():
        g = next((g for g, keys in PANEL_GROUPS.items() if k in keys), "other")
        a = ago.get(k)
        groups[g][k] = {"name": r.get("n") or k, "t": str(r.get("t") or "")[:5], "p": r.get("p"), "pct": r.get("pct"),
                        "d30_pct": round((r["p"] / a["p"] - 1) * 100, 2) if a and a.get("p") else None,
                        "source": "panel_minute.jsonl"}
    ts = [v.get("t") for g in groups.values() for v in g.values() if v.get("t")]
    return {"t": max(ts) if ts else None, "source": "panel_minute.jsonl",
            "quality": "live" if ts else "missing", "groups": groups}


def overnight_now(day, at):
    """隔夜外围：premarket_global.json（盘前 08:xx 已有）优先；否则 global_kline 的 T-1 收盘。"""
    f = MKT / day / "premarket_global.json"
    if f.exists():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            ts = str(d.get("抓取时间") or "")
            if ts and len(ts) >= 19 and ts[11:19] > str(at)[:8]:
                return {"source": "premarket_global.json", "quality": "missing", "t": ts,
                        "reason": f"盘前外围 {ts[11:19]} 才抓取, as_of {at} 尚不可见", "data": {}}
            return {"source": "premarket_global.json", "quality": "live", "t": ts,
                    "available_at": dt.datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"),
                    "data": {k: d.get(k) for k in ("美股AI硬件", "美股指数", "亚太", "纳指期货", "方向", "风险备注")}}
        except (OSError, ValueError):
            pass
    rows = []
    for r in _rows(MKT / day / "global_kline.jsonl"):
        if r.get("source") and r.get("close") is not None:
            rows.append({k: r.get(k) for k in ("symbol", "tradeDate", "close", "preClose")})
    if rows:
        return {"source": "global_kline.jsonl", "quality": "daily_only", "t": None,
                "data": rows[:20]}
    return {"source": "global/premarket", "quality": "missing", "t": None, "data": {}}


def market_context(day, at):
    """A股指数 + 日韩/恒生科技 + A50/小纳指 + 隔夜外围，统一给 chain 02 和 P3 situation。"""
    indices, idx_t = index_now(day, at)
    panel = panel_now(day, at)
    overnight = overnight_now(day, at)
    a_share = {}
    # 3 秒 index_snap 优先（有 pct）
    for s, r in (indices or {}).items():
        a_share[s] = {"name": r.get("name") or s, "t": r.get("t"), "p": r.get("p"), "pct": r.get("pct"),
                      "source": "index_snap.jsonl"}
    # panel 补齐科创50/沪深300等，且不覆盖已有 3 秒；panel 键名映射到指数代码
    pmap = {"SH": "sh000001", "SZ": "sz399001", "CYB": "sz399006", "GZ2000": "sz399303",
            "KC50": "sh000688", "HS300": "sh000300"}
    for k, v in (panel.get("groups") or {}).get("a_share", {}).items():
        key = pmap.get(k, k)
        if key in a_share:
            continue
        a_share[key] = {**v, "source": "panel_minute.jsonl"}
    ts = [v.get("t") for v in a_share.values() if v.get("t")]
    t = max(ts) if ts else panel.get("t")
    age = (_sec(at) - _sec(t)) if (t and _sec(at) is not None and _sec(t) is not None) else None
    return {"t": t, "source": "index_snap.jsonl+panel_minute.jsonl", "age_s": age,
            "stale": bool(age is not None and age > 60),
            "a_share": a_share,
            "asia": (panel.get("groups") or {}).get("asia", {}),
            "futures": (panel.get("groups") or {}).get("futures", {}),
            "other": (panel.get("groups") or {}).get("other", {}),
            "overnight": overnight,
            "quality": "live" if a_share else ("partial" if panel.get("quality") == "live" else "missing")}


def themes_now(day, at):
    """T 日 ≤at 的涨停题材热度：精确标签 + 拆分概念（光伏+铝 拆成 光伏/铝）。
    来源 mood.jsonl 的 up 明细；5 分钟粒度，t 是快照时间，不是 as_of 的秒级。"""
    mood = latest_jsonl(MKT / day / "mood.jsonl", at)
    if not mood:
        return {"t": None, "source": "mood.jsonl", "age_s": None, "stale": True,
                "exact": [], "concepts": [], "top_exact": None, "top_concept": None, "quality": "missing"}
    up = mood.get("up") or []
    zb = {}
    for x in mood.get("zb_list") or []:
        if len(x) > 2 and x[2]:
            zb[str(x[2])] = zb.get(str(x[2]), 0) + 1
    exact, concepts = {}, {}
    for row in up:
        try:
            c, n, lb, why, t = row[:5]
        except (TypeError, ValueError):
            continue
        if not why:
            continue
        e = exact.setdefault(str(why), {"theme": str(why), "n": 0, "max_board": 0, "members": [], "zb": zb.get(str(why), 0)})
        e["n"] += 1
        e["max_board"] = max(e["max_board"], int(lb or 0))
        e["members"].append({"code": c, "name": n, "board": lb, "first_t": t})
        for p in set(_parts(why)):
            q = concepts.setdefault(p, {"concept": p, "n": 0, "max_board": 0, "members": []})
            q["n"] += 1
            q["max_board"] = max(q["max_board"], int(lb or 0))
            q["members"].append({"code": c, "name": n, "board": lb})
    ex = sorted(exact.values(), key=lambda x: (-x["n"], -x["max_board"], -sum(m.get("board", 0) for m in x["members"]), x["theme"]))
    cp = sorted(concepts.values(), key=lambda x: (-x["n"], -x["max_board"], x["concept"]))
    total_ex = sum(x["n"] for x in ex)
    total_cp = sum(x["n"] for x in cp)
    rank_ex = _rank_dynamic(ex, total_ex)
    rank_cp = _rank_dynamic(cp, total_cp)
    for i, x in enumerate(rank_ex, 1):
        x["rank"] = i
    for i, x in enumerate(rank_cp, 1):
        x["rank"] = i
    t = str(mood.get("t") or "")
    age = (_sec(at) - _sec(t)) if (t and _sec(at) is not None and _sec(t) is not None) else None
    return {"t": t, "source": "mood.jsonl", "age_s": age, "stale": bool(age is not None and age > 360),
            "exact": rank_ex, "concepts": rank_cp,
            "ranked_exact": rank_ex, "ranked_concepts": rank_cp,
            "n_exact": len(rank_ex), "n_concepts": len(rank_cp),
            "n_rule": "core=涨停≥2家或最高≥3板；再按强弱补单家题材到覆盖80%涨停(上限12)；全是单家时取活跃题材60%(至少1、最多8)",
            "top_exact": rank_ex[0] if rank_ex else None, "top_concept": rank_cp[0] if rank_cp else None,
            "quality": "live"}


def _rank_dynamic(items, total, cap=12):
    """按强弱排序后取动态 n：不是固定前 6/8，而是看当天有多少成规模题材 + 覆盖度。"""
    if not items:
        return []
    core = [x for x in items if x.get("n", 0) >= 2 or x.get("max_board", 0) >= 3]
    if core:
        selected = list(core[:cap])
        covered = sum(x.get("n", 0) for x in selected)
        rest = [x for x in items if x not in core]
        for x in rest:
            if len(selected) >= cap or (total and covered / total >= 0.8):
                break
            selected.append(x)
            covered += x.get("n", 0)
        return selected
    # 全是单家题材：按活跃题材数量动态取 60%，至少 1、最多 8
    n = min(len(items), max(1, min(8, int(round(len(items) * 0.6)))))
    return items[:n]


_THEME_UNION = {"key": None, "val": None}


def themes_union(day, at):
    """T 日 ≤at 所有 mood 快照的涨停成员并集：code→themes/board/last_t；theme_n=各题材最大家数。

    为什么要并集：S4a 是炸板信号，票炸板后会从最新 mood.up 消失；只看最新快照会把它判成“无题材”。
    并集只用于“这个票今天属于什么题材、几板”，题材强度仍取 ≤at 的可见快照，不看未来。
    """
    key = (day, str(at)[:5])
    if _THEME_UNION["key"] == key:
        return _THEME_UNION["val"]
    code, theme_n, last_t = {}, {}, None
    for r in _rows(MKT / day / "mood.jsonl"):
        t = str(r.get("t") or "")
        if not t or t > at:
            continue
        last_t = max(last_t or "", t)
        counts = {}
        for row in r.get("up") or []:
            try:
                c, n, lb, why, ft = row[:5]
            except (TypeError, ValueError):
                continue
            ths = _parts(why)
            if not ths:
                continue
            e = code.setdefault(str(c), {"themes": set(), "board": 0, "last_t": t})
            e["themes"].update(ths)
            e["board"] = max(e["board"], int(lb or 0))
            e["last_t"] = max(e["last_t"], t)
            for th in set(ths):
                counts[th] = counts.get(th, 0) + 1
        for th, n in counts.items():
            theme_n[th] = max(theme_n.get(th, 0), n)
        for row in r.get("zb_list") or []:
            if len(row) >= 3 and row[2]:
                c = str(row[0])
                ths = _parts(row[2])
                if ths:
                    e = code.setdefault(c, {"themes": set(), "board": 0, "last_t": t})
                    e["themes"].update(ths)
                    e["last_t"] = max(e["last_t"], t)
    val = {"t": last_t, "source": "mood.jsonl≤at 并集", "quality": "live" if code else "missing",
           "code": {k: {**v, "themes": sorted(v["themes"])} for k, v in code.items()},
           "theme_n": theme_n}
    _THEME_UNION.update(key=key, val=val)
    return val


def flow_now(day, at):
    """T 日 ≤at 的板块资金流（行业/概念），只保留净流入/流出前 8；来源 sector_flow.jsonl。"""
    p = MKT / day / "sector_flow.jsonl"
    if not p.exists():
        return {"t": None, "source": "sector_flow.jsonl", "age_s": None, "stale": True,
                "industry": {"in": [], "out": []}, "concept": {"in": [], "out": []}, "quality": "missing"}
    latest = {}
    for r in _rows(p):
        t = str(r.get("t") or "")
        if t and t <= at:
            latest[str(r.get("kind") or "")] = r
    out = {"t": None, "source": "sector_flow.jsonl", "age_s": None, "stale": True,
           "industry": {"in": [], "out": []}, "concept": {"in": [], "out": []}, "quality": "missing"}
    for kind, label in (("industry", "industry"), ("concept", "concept")):
        r = latest.get(kind) or {}
        items = r.get("items") or []
        if not items:
            continue
        ins = sorted(items, key=lambda x: -(x.get("main_net_in") or 0))[:8]
        outs = sorted(items, key=lambda x: (x.get("main_net_in") or 0))[:8]
        out[label] = {"in": ins, "out": outs, "src": r.get("src"), "metric": r.get("metric")}
        t = str(r.get("t") or "")
        if t and (out["t"] is None or t > out["t"]):
            out["t"] = t
        out["quality"] = "live"
    if out["t"]:
        age = (_sec(at) - _sec(out["t"])) if (_sec(at) is not None and _sec(out["t"]) is not None) else None
        out["age_s"], out["stale"] = age, bool(age is not None and age > 360)
    return out


def _yi(x):
    try:
        return f"{float(x) / 1e8:+.1f}亿"
    except (TypeError, ValueError):
        return "-"


_MIDDAY_TIMES = {}


def midday_publish_times(day):
    """CLS 午评 / 午间涨停分析的发布时间（as-of 的权威时刻）；DB 不可用=空，不猜。
    缓存 60 秒：长效进程（recall worker）在 11:00 查过一次空，11:31 发布后也要能刷新到。"""
    hit = _MIDDAY_TIMES.get(day)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    out = {}
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"))
        import manual_backfill as MB
        c = MB.db().cursor()
        c.execute("""select title,publish_time from investment_tool.cls_telegraph
                     where is_deleted=0 and level='B' and publish_time>=%s and publish_time<%s
                       and (title like '%%午评%%' or title like '%%午间涨停分析%%')
                     order by publish_time""", (day + " 00:00:00", day + " 23:59:59"))
        for title, pt in c.fetchall():
            t = str(pt)[11:19] if pt else ""
            if not t:
                continue
            if "午评" in str(title) and "午评" not in out:
                out["午评"] = t
            if "午间涨停分析" in str(title) and "午间涨停分析" not in out:
                out["午间涨停分析"] = t
        c.close()
    except Exception:   # noqa: BLE001
        out = {}
    _MIDDAY_TIMES[day] = (time.time(), out)
    return out


def _md_file(day):
    return next(iter(ROOT.glob(f"md/*/{day}.md")), None)


def _md_section(text, name):
    m = re.search(rf"^{re.escape('## ' + name)}\s*$.*?(?=^## |\Z)", text, re.M | re.S)
    if not m:
        return ""
    body = m.group(0)
    body = re.sub(r"^## .*?\n", "", body, count=1).strip()
    if not body or body in ("(暂无)", "暂无"):
        return ""
    return body


def midday_now(day, at, full=False):
    """午评 / 午间涨停分析（md）的 as-of 版本。
    可用时刻 = CLS 电报 publish_time（11/06: 午评 11:31:14 / 午间涨停 11:38:47），不是文件 mtime；
    这样回放 10:30 不会读到 11:38 才发布的内容。"""
    f = _md_file(day)
    times = midday_publish_times(day)
    if not f or not times:
        return {"t": None, "source": "md", "quality": "missing", "sections": {}, "brief": {}}
    text = f.read_text(encoding="utf-8", errors="replace")
    sections, brief = {}, {}
    for name in ("午评", "午间涨停分析"):
        pt = times.get(name)
        if not pt or pt > str(at)[:8]:
            continue
        body = _md_section(text, name)
        if not body:
            continue
        sections[name] = {"publish_time": pt, "text": body if full else None,
                          "len": len(body),
                          "headings": [x[4:].strip() for x in body.splitlines() if x.startswith("### ")]}
        if name == "午评":
            m = re.search(r"\*\*概况：\*\*\s*(.+)", body)
            brief[name] = (m.group(1).strip() if m else body[:160])
        else:
            brief[name] = " / ".join(sections[name]["headings"][:12]) or body[:160]
    ts = [v["publish_time"] for v in sections.values()]
    return {"t": max(ts) if ts else None, "source": str(f.relative_to(ROOT)),
            "quality": "live" if sections else "missing", "sections": sections, "brief": brief,
            "publish_times": {k: times.get(k) for k in ("午评", "午间涨停分析")}}


def midday_block(day, at):
    """给 01 的午间 md 全文节；未发布返回空串（不占位）。"""
    m = midday_now(day, at, full=True)
    if m.get("quality") != "live":
        return ""
    L = [f"## 午间复盘（md，按 CLS 发布时间 as-of；来源 {m['source']}）"]
    for name in ("午评", "午间涨停分析"):
        s = (m.get("sections") or {}).get(name)
        if not s:
            continue
        L.append(f"### {name}（{s['publish_time']} 发布，{s['len']} 字）")
        L.append(s.get("text") or "")
    L.append("(午评/午间涨停分析是午间已发布内容；不是收盘后才知道的；02 只放摘要，全文在此)")
    return "\n".join(L)


def market_brief(day, at):
    """给 01 的「盘面题材/资金」紧凑节：直接回答“此刻涨停最多是什么概念、资金净流入哪些板块”。"""
    th = themes_now(day, at)
    fl = flow_now(day, at)
    L = [f"## 盘面题材 / 资金（截至 {at}）"]
    if th.get("quality") == "live":
        top = " / ".join(f"#{x.get('rank')} {x['theme']} {x['n']}家(最高{x['max_board']}板)" for x in (th.get("exact") or []))
        cp = " / ".join(f"#{x.get('rank')} {x['concept']} {x['n']}家(最高{x['max_board']}板)" for x in (th.get("concepts") or []))
        L.append(f"- 涨停题材强弱(精确标签, {th.get('t')} 快照, 动态 n={th.get('n_exact')}): {top or '-'}")
        L.append(f"- 拆分概念强弱(按 + 拆开; 一只票可进多个, n={th.get('n_concepts')}): {cp or '-'}")
        L.append(f"- 动态 n 口径: {th.get('n_rule')}")
    else:
        L.append(f"- 涨停题材: 缺失({th.get('quality')})")
    if fl.get("quality") == "live":
        for kind, label in (("industry", "行业"), ("concept", "概念")):
            fg = fl.get(kind) or {}
            metric_label = "净流入" if fg.get("src") == "sina_moneyflow" else "主力净流入"
            ins_rows = [x for x in fg.get("in", []) if (x.get("main_net_in") or 0) > 0][:5]
            out_rows = [x for x in fg.get("out", []) if (x.get("main_net_in") or 0) < 0][:5]
            ins = " / ".join(f"{x.get('name')} {_yi(x.get('main_net_in'))}(涨跌{x.get('pct')}%)" for x in ins_rows)
            outs = " / ".join(f"{x.get('name')} {_yi(x.get('main_net_in'))}" for x in out_rows)
            L.append(f"- {label}{metric_label}前5({fg.get('src') or '-'}): {ins or '-'}")
            L.append(f"- {label}{metric_label}流出前5: {outs or '-'}")
        # 交叉：涨停最多的概念里，哪些板块资金是净流入/净流出
        if th.get("quality") == "live":
            items = (fl.get("concept") or {}).get("in", []) + (fl.get("concept") or {}).get("out", [])
            cross = []
            for c in (th.get("concepts") or [])[:8]:
                name = str(c.get("concept") or "")
                hit = next((x for x in items if name and (x.get("name") == name or name in str(x.get("name") or "")
                                                           or str(x.get("name") or "") in name)), None)
                if hit:
                    cross.append(f"{name}(涨停{c.get('n')}家) {_yi(hit.get('main_net_in'))}")
            if cross:
                L.append("- 涨停最多概念 × 板块资金: " + " / ".join(cross[:6]))
        L.append(f"- 资金流口径: 东财=板块主力净额；新浪=板块净流入(netamount)，不同源不直接比；{fl.get('t')} 快照，5 分钟一次，stale={fl.get('stale')}")
    else:
        L.append(f"- 板块资金流: 缺失({fl.get('quality')}; 看 sector_flow.jsonl 是否在采)")
    return "\n".join(L)


def signals_block(day, at, code):
    """给 01 的紧凑信号节：本票全量（>40 条只留最近 40）+ 市场聚合。"""
    s = signals_now(day, at, code)
    lines = [f"## 今日信号（本票 {code}, 截至 {at}, 来源 signals.jsonl）"]
    if not s["subject"]:
        lines.append("- 无信号（或不在信号名单）")
    else:
        lines.append("| 时间 | 信号 | 价 | 说明 |")
        lines.append("|---|---|---|---|")
        for r in s["subject"]:
            det = str(r.get("detail") or "").replace("|", "｜")[:120]
            lines.append(f"| {r.get('t')} | {r.get('sig')} {r.get('sig_name') or ''} | {r.get('px')} | {det} |")
        if s["subject_count"] > len(s["subject"]):
            lines.append(f"(共 {s['subject_count']} 条，只列最近 {len(s['subject'])} 条；要看别的用 ./q signals {code} {day} {at})")
    m = s["market"]
    if m["count"]:
        t = " / ".join(f"{k} {v}" for k, v in list(m["by_type"].items())[:10])
        top = "、".join(f"{c}({n})" for c, n in m["top_codes"])
        lines.append(f"\n## 市场信号（截至 {at}，共 {m['count']} 条）\n- 按类型: {t}\n- 信号最多: {top}")
    return "\n".join(lines)


def market_now(day, at, code=None, include_book=True):
    indices, idx_t = index_now(day, at)
    index = indices.get("sh000001") or {}
    mood = latest_jsonl(MKT / day / "mood.jsonl", at)
    book = latest_for_symbol(code, day, at) if (code and include_book) else None
    auc = latest_jsonl(MKT / day / "auction_live_open.json", at) if (MKT / day / "auction_live_open.json").exists() else None
    mood_t = (mood or {}).get("t")
    book_t = (book or {}).get("t")
    now_s = _sec(at) or 0
    out = {
        "index": {"t": idx_t, "source": "index_snap.jsonl", "age_s": now_s - _sec(idx_t) if idx_t else None,
                  "stale": bool(idx_t and now_s - _sec(idx_t) > 10), "value": index or {}, "indices": indices},
        "mood": {"t": mood_t, "source": "mood.jsonl", "age_s": now_s - _sec(mood_t) if mood_t else None,
                 "stale": bool(mood_t and now_s - _sec(mood_t) > 360), "value": {k: mood.get(k) for k in
                  ("zt", "dt", "rise", "fall", "avg", "zb", "max_board")} if mood else {}},
        "book": {"t": book_t, "source": "book_snap.jsonl", "age_s": now_s - _sec(book_t) if book_t else None,
                 "stale": bool(book_t and now_s - _sec(book_t) > 15),
                 "value": {k: book.get(k) for k in ("p", "a", "v", "b", "k")} if book else {}},
        "auction": {"source": "auction_live_open.json", "value": auc} if auc else None,
        "themes": themes_now(day, at),
        "flow": flow_now(day, at),
        "midday": midday_now(day, at, full=False),
        "market_context": market_context(day, at),
    }
    if code:
        out["minute"] = minute_bars(code, day, at)
        out["signals"] = signals_now(day, at, code)
    return out


def memory_from_pack(knowledge):
    """knowledge = get_context_pack(...) 的结果；memory 只保留决策需要的聚合。"""
    if not knowledge:
        return {"quality": "missing"}
    c = knowledge.get("context") or {}
    return {"as_of": c.get("as_of"), "available_at": c.get("available_at"), "context_id": c.get("context_id"),
            "market": (c.get("market") or {}).get("features") or {k: c.get("market", {}).get(k) for k in ("cycle", "zt", "rise", "fall", "avg")},
            "dimensions": c.get("dimensions") or {},
            "instrument": (c.get("instrument") or {}).get("features") or {},
            "quality": "memory" if c else "missing",
            "source": "context_snapshot"}


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def snapshot(day, at, code=None, knowledge=None, persist=True, include_book=True):
    """返回一个 as_of 世界快照；knowledge 传了就不重复读 context_pack，否则按需自取。
    include_book=False 用于样本卡批量构建（只读分钟/情绪，不扫 30MB 的 3 秒盘口）。
    WORLD_SNAPSHOT_PERSIST=0 时不落盘（回放隔离用）。"""
    at = str(at)[:8]
    persist = persist and os.environ.get("WORLD_SNAPSHOT_PERSIST", "1") != "0"
    if knowledge is None and code:
        try:
            from store import KnowledgeStore
            from context_pack import get_context_pack
            st = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
            try:
                knowledge = get_context_pack(st, code, f"{day}T{at}", purpose="chain04", budget="small")
            finally:
                st.close()
        except Exception:   # noqa: BLE001  缺情境不拦快照；memory 标 missing
            knowledge = None
    now = market_now(day, at, code, include_book=include_book)
    mem = memory_from_pack(knowledge)
    body = {"as_of": f"{day}T{at}", "day": day, "code": code or "",
            "now": now, "memory": mem,
            "provenance": {"now": {k: {"t": (v or {}).get("t"), "source": (v or {}).get("source")}
                                  for k, v in now.items() if isinstance(v, dict)},
                           "memory": {k: mem.get(k) for k in ("as_of", "available_at", "source")}},
            "missing": [k for k, v in (("minute", now.get("minute")), ("book", now.get("book")),
                                        ("index", now.get("index")), ("mood", now.get("mood")),
                                        ("themes", now.get("themes")), ("flow", now.get("flow")),
                                        ("midday", now.get("midday")), ("market_context", now.get("market_context")))
                         if not (v or {}).get("value") and not (v or {}).get("count") and not (v or {}).get("t")],
            "stale": [k for k, v in now.items() if isinstance(v, dict) and v.get("stale")]}
    body["snapshot_id"] = "sha1:" + hashlib.sha1(_canon({"as_of": body["as_of"], "code": code, "now": now, "memory": mem}).encode("utf-8")).hexdigest()[:20]
    if persist:
        try:
            d = LIVE / day / "world"
            d.mkdir(parents=True, exist_ok=True)
            f = d / f"{at.replace(':', '')}{('_' + str(code)) if code else ''}.json"
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(f)
        except OSError:
            pass
    return body


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("day")
    ap.add_argument("at")
    ap.add_argument("--code", default="")
    a = ap.parse_args()
    print(json.dumps(snapshot(a.day, a.at, a.code or None, persist=False), ensure_ascii=False, indent=1)[:6000])
