# -*- coding: utf-8 -*-
"""明天【买入】信号的 1/2/3/4/5 分钟档回放（统一可执行口径）。

旧信号：results/_live/<D>/signals.jsonl，过 odds_gate + 当前 _card_state==买入。
新信号：N6/L1/Z1/T91 用 3 秒 book_snap 首次触发（早盘网格只到 10:00）。
可见时间：检测后 9 秒（fast 车道近似）；成交：可见后的下一分钟收盘。
T+1：先卖旧仓，[09:30, 买入档结束] 内 -6% 止损，否则档末分钟收盘卖；再考虑新买入。
同码指数、整分钟封死涨停买不进的事件排除。零 token，只读历史，不写正式 _live。
"""
import argparse
import bisect
import collections
import csv
import gzip
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signals as S  # noqa: E402
import grade_replay_fast as GF  # noqa: E402  11/09 前无 grade，用项目现有 as-of 快速情境补算
import stock_type as _ST  # noqa: E402

# 研究进程内缓存重复分类/ regime 读取；不改变结果，只避免同一票每天数十次重复磁盘计算。
_ST_ORIGINAL = _ST.classify
_ST_CACHE = {}


def _stock_type_cached(code, day):
    key = (str(code), str(day))
    if key not in _ST_CACHE:
        _ST_CACHE[key] = _ST_ORIGINAL(code, day)
    return _ST_CACHE[key]


_ST.classify = _stock_type_cached
_REGIME_ORIGINAL = GF.SC._regime_of
_REGIME_CACHE = {}


def _regime_cached(day):
    if day not in _REGIME_CACHE:
        _REGIME_CACHE[day] = _REGIME_ORIGINAL(day)
    return _REGIME_CACHE[day]


GF.SC._regime_of = _regime_cached
# 相似案例只补 reasons，不参与 grade/action/score/prob；回放禁用其远程慢查询。
_CASE_HINT_ORIGINAL = GF.SG._case_hint
GF.SG._case_hint = lambda ev, ctx, action: None

MKT = ROOT / "downloads/market"
LIVE = ROOT / "results/_live"
FEE = 0.001
VISIBLE_LAG_S = 9
ANCHOR = "09:35"
HORIZON = "09:55"
WIDTHS = (5, 4, 3, 2, 1)
EVENT_START = "09:35:00"
EVENT_END = "09:56:00"
NEW_END = "10:00:00"
ALL_DAY_NEW = False
VERSION = 3

_DR, _MN, _NAMES, _PB, _LD2, _TAGS = {}, {}, {}, {}, {}, {}
_EVENTS = {}


def hm_to_min(x):
    return int(x[:2]) * 60 + int(x[3:5])


def min_to_hm(x):
    return f"{x // 60:02d}:{x % 60:02d}"


def add_seconds(t, n):
    sec = int(t[:2]) * 3600 + int(t[3:5]) * 60 + int(t[6:8] if len(t) >= 8 else 0) + n
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def sym(c):
    return ("sh" if c[0] in "659" else "sz") + c


def days(start, end):
    return [p.name for p in sorted(MKT.iterdir()) if p.is_dir()
            and start <= p.name <= end and (p / "kline_day.jsonl").exists()
            and (LIVE / p.name / "signals.jsonl").exists()]


def all_days(end):
    return [p.name for p in sorted(MKT.iterdir()) if p.is_dir()
            and "2026-10-01" <= p.name <= end and (p / "kline_day.jsonl").exists()]


def dr(d):
    if d not in _DR:
        out = {}
        for l in (MKT / d / "kline_day.jsonl").open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            out[str(r.get("symbol") or "")] = r
        _DR[d] = out
    return _DR[d]


def mn(d, wanted=None):
    if d not in _MN:
        wanted = set(wanted or [])
        out = {}
        # extra -> full minute -> live，后写覆盖；禁止“有 live 就 break”。
        for fn in ("kline_minute_extra.jsonl", "kline_minute.jsonl", "kline_minute_live.jsonl"):
            p = MKT / d / fn
            if not p.exists():
                continue
            for l in p.open(encoding="utf-8"):
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                s, bt = str(r.get("symbol") or ""), str(r.get("barTime") or "")[11:16]
                if wanted and s not in wanted:
                    continue
                if len(bt) == 5:
                    out.setdefault(s, {})[bt] = r
        _MN[d] = out
    return _MN[d]


def prepare(ds, end):
    """逐日构建事件；分钟线只留当天和前一天事件票，避免 28 天全市场驻留内存。"""
    prev_codes = set()
    for i, d in enumerate(ds):
        ev = events(d, end)
        wanted = {sym(x["code"]) for x in ev} | {sym(c) for c in prev_codes}
        mn(d, wanted)
        prev_codes = {x["code"] for x in ev}
        GF._BARS.clear()   # 快速补 grade 的日线缓存按日释放，避免全市场数千文件常驻。
        print(f"prepare {i+1}/{len(ds)} {d} events={len(ev)} minute_codes={len(wanted)}", flush=True)


def names(d):
    if d not in _NAMES:
        out = {}
        p = MKT / d / "security_master.jsonl"
        if p.exists():
            for l in p.open(encoding="utf-8"):
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                c, n = str(r.get("code") or ""), str(r.get("name") or "")
                if len(c) == 6 and n:
                    out.setdefault(c, n)
        _NAMES[d] = out
    return _NAMES[d]


def prev_board(d, end):
    key = (d, end)
    if key in _PB:
        return _PB[key]
    ds = [x for x in all_days(end) if x < d][-10:]
    st = {}
    ambiguous = S._ambiguous_local_codes(d)
    for x in ds:
        cur = {}
        for s, r in dr(x).items():
            c = s[2:]
            if len(c) != 6 or c in ambiguous:
                continue
            try:
                sealed = r.get("limitUp") and r.get("close") is not None and float(r["close"]) >= float(r["limitUp"]) - 0.005
            except (TypeError, ValueError):
                sealed = False
            cur[c] = st.get(c, 0) + 1 if sealed else 0
        st = cur
    _PB[key] = st
    return st


def prev_two_ld(d, end):
    key = (d, end)
    if key in _LD2:
        return _LD2[key]
    ds = [x for x in all_days(end) if x < d][-2:]
        # 指数同码不进入跌停规则。
    ambiguous = S._ambiguous_local_codes(d)
    sets = []
    for x in ds:
        cur = set()
        for s, r in dr(x).items():
            c = s[2:]
            if len(c) != 6 or c in ambiguous:
                continue
            try:
                if r.get("limitDown") and r.get("close") is not None and abs(float(r["close"]) - float(r["limitDown"])) < 0.01:
                    cur.add(c)
            except (TypeError, ValueError):
                pass
        sets.append(cur)
    out = sets[0] & sets[1] if len(sets) == 2 else set()
    _LD2[key] = out
    return out


def tags(d, ledger):
    key = (d, ledger)
    if key in _TAGS:
        return _TAGS[key]
    out = set()
    p = LIVE / d / "mentor_recent.json"
    if p.exists():
        try:
            for c, v in (json.loads(p.read_text(encoding="utf-8")).get("codes") or {}).items():
                ts = v.get("tags") or []
                if any(ledger in str(x) for x in ts) and any("买" in str(x) or "持" in str(x) for x in ts):
                    out.add(str(c))
        except (OSError, ValueError, TypeError):
            pass
    _TAGS[key] = out
    return out


def regrade_old(d, e):
    """11/09 前原始事件无 grade：按当时 mood/日线/板块情境补算；不写正式 signals.jsonl。"""
    c, t, px = str(e.get("code") or ""), e.get("t"), e.get("px")
    b = GF.bars(c)
    if not b or not t or not px:
        return None
    pv = GF.prev_close(b, d)
    if not pv:
        return None
    ev = dict(e)
    ev["hold"] = False
    r = dr(d).get(sym(c)) or {}
    try:
        pc = float(r.get("preClose") or pv)
        up = float(r.get("limitUp") or 0)
        ev.setdefault("pct", round((float(px) / pc - 1) * 100, 2))
        if up:
            ev.setdefault("to_up", round((float(px) / up - 1) * 100, 2))
            ev.setdefault("lim", round((up / pc - 1) * 100))
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    try:
        lim = GF.limit_pct(c)
        probe = dict(ev)
        probe["grade"] = {"action": "buy"}
        if S._card_state(probe, S.cat_of(probe)[1]) != "买入":
            return None
        ctx = GF.ctx_fast(d, c, t, px, b, pv, lim)
        ev["grade"] = GF.SG.grade(ev, ctx)
        ev["regraded"] = True
        return ev
    except Exception:
        return None


def old_events(d):
    """统一用检测事件，不混用 push_log；fast 车道统一加 9 秒可见延迟。"""
    S.load_stance(d)
    out = []
    ambiguous = S._ambiguous_local_codes(d)
    for l in (LIVE / d / "signals.jsonl").open(encoding="utf-8"):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        c = str(e.get("code") or "")
        raw_t = str(e.get("t") or "")
        if raw_t < EVENT_START or raw_t >= EVENT_END or len(c) != 6 or c[:2] in ("11", "12"):
            continue
        if not isinstance(e.get("grade"), dict):
            e = regrade_old(d, e) or {}
        if (e.get("grade") or {}).get("action") != "buy" or e.get("shadow_rule") or e.get("new_rule"):
            continue
        if len(c) != 6 or c[:2] in ("11", "12") or c in ambiguous or not e.get("t") or not e.get("px"):
            continue
        try:
            if not S.odds_gate(e) or S._card_state(e, S.cat_of(e)[1]) != "买入":
                continue
        except Exception:
            continue
        out.append({"D": d, "t": e["t"], "available_t": add_seconds(e["t"], VISIBLE_LAG_S),
                    "code": c, "name": e.get("name") or names(d).get(c, c), "sig": e["sig"],
                    "px": float(e["px"]), "new": 0, "source": "old_regraded" if e.get("regraded") else "old_signals"})
    return out


def new_events_exact(d, end):
    """只扫新规则候选的 3 秒行；早盘网格需要 N6/L1/Z1/T91，截至 10:00 足够。"""
    D = dr(d)
    pb = prev_board(d, end)
    ld2 = prev_two_ld(d, end)
    tL, tZ = tags(d, "liuyiqing"), tags(d, "zhiyingjuexin")
    tQ = tags(d, "lianghuaxiaohao") if ALL_DAY_NEW else set()
    ambiguous = S._ambiguous_local_codes(d)
    candidates = {c for c, n in pb.items() if n >= 3 or (ALL_DAY_NEW and n >= 1)} | tL | tZ | tQ | ld2
    candidates = {c for c in candidates if len(c) == 6 and c[0] in "036"
                  and not c.startswith(("688", "689", "8", "4", "920")) and c not in ambiguous}
    meta = {}
    wanted = set()
    for c in candidates:
        r = D.get(sym(c)) or {}
        try:
            pc = float(r.get("preClose") or 0)
        except (TypeError, ValueError):
            pc = 0
        if pc <= 0:
            continue
        meta[c] = {"pc": pc, "dn": float(r.get("limitDown") or 0), "pb": pb.get(c, 0),
                   "open": None, "done": set()}
        wanted.add(sym(c))
    out = []
    p = MKT / d / "book_snap.jsonl.gz"
    if not p.exists() or not wanted:
        return out
    S.load_stance(d)
    no_buy = {c for c, st in (S._STANCE.get("map") or {}).items() if st == "no_buy"}
    with gzip.open(p, "rt", encoding="utf-8", errors="replace") as fh:
        for l in fh:
            # 文件实际为紧凑 JSON（{"s":"sz...","t":"..."}）；兼容带空格版本。
            if l.startswith('{"s":"'):
                s0 = l[6:14]
            elif l.startswith('{"s": "'):
                s0 = l[7:15]
            else:
                continue
            if len(l) < 30 or s0 not in wanted:
                continue
            try:
                t = l.split('"t":', 1)[1].lstrip(' "')[:8]
            except IndexError:
                continue
            if t < "09:25:00" or t > NEW_END:
                continue
            try:
                r = json.loads(l)
            except ValueError:
                continue
            s, t = str(r.get("s") or ""), str(r.get("t") or "")
            c = s[2:]
            m = meta.get(c)
            if not m:
                continue
            try:
                px = float(r.get("p") or 0)
            except (TypeError, ValueError):
                continue
            if px <= 0:
                continue
            if t < "09:30:00":
                m["open"] = px
                continue
            if t < S.CARD_OBSERVE_BEFORE:
                continue
            pct = (px / m["pc"] - 1) * 100
            sig = None
            if m["pb"] >= 3 and t <= "10:00:00" and -5.0 <= pct <= -2.0:
                sig = "N6"
            elif c in tL and m["pb"] == 0 and t <= "10:30:00" and -5.0 <= pct <= -2.0:
                sig = "L1"
            elif c in tZ and m["pb"] == 0 and t <= "10:30:00" and 5.0 <= pct < 9.0:
                sig = "Z1"
            elif ALL_DAY_NEW and c in tQ and m["pb"] == 0 and "10:30:00" <= t <= "11:30:00" and 2.0 <= pct < 5.0:
                sig = "Q1"
            elif ALL_DAY_NEW and m["pb"] == 1 and "13:00:00" <= t <= "14:00:00" and -5.0 <= pct <= -2.0:
                sig = "N7"
            elif ALL_DAY_NEW and 2 <= m["pb"] <= 3 and "14:00:00" <= t <= "14:56:59" and pct >= 9.0:
                sig = "N8"
            elif c in ld2 and t <= "09:35:59" and m["open"] and m["dn"] and m["open"] > m["dn"] + 0.005:
                sig = "T91"
            if not sig or sig in m["done"]:
                continue
            m["done"].add(sig)
            if c in no_buy:
                continue
            out.append({"D": d, "t": t, "available_t": add_seconds(t, VISIBLE_LAG_S),
                        "code": c, "name": names(d).get(c, c), "sig": sig, "px": px,
                        "new": 1, "source": "new_book_3s"})
    return out


def events(d, end, reuse=False):
    if d in _EVENTS:
        return _EVENTS[d]
    ev = old_events(d) + new_events_exact(d, end)
    ev.sort(key=lambda x: (x["available_t"], x["code"], -x["new"], x["sig"]))
    _EVENTS[d] = ev
    return ev


def buckets(width):
    out = []
    a, horizon = hm_to_min(ANCHOR), hm_to_min(HORIZON)
    while a < horizon:
        b = a + width
        out.append((min_to_hm(a), min_to_hm(b)))
        a = b
    return out


def bucketed(ev, width):
    bs = buckets(width)
    out = {a: [] for a, _ in bs}
    for e in ev:
        for a, b in bs:
            if a <= e["available_t"] < b:
                out[a].append(e)
                break
    for a in out:
        # 同一档同票只保留第一张可见买入卡；新规则同刻优先仅影响信号标签。
        seen, ded = set(), []
        for e in sorted(out[a], key=lambda x: (x["available_t"], x["code"], -x["new"], x["sig"])):
            if e["code"] in seen:
                continue
            seen.add(e["code"])
            ded.append(e)
        out[a] = ded
    return out, bs


def next_fill(d, e):
    bars = mn(d).get(sym(e["code"])) or {}
    minute = e["available_t"][:5]
    for t in sorted(bars):
        if t <= minute:
            continue
        b = bars[t]
        try:
            px = float(b.get("close") or 0)
            lo, hi = float(b.get("low") or px), float(b.get("high") or px)
        except (TypeError, ValueError):
            continue
        if px <= 0:
            continue
        r = dr(d).get(sym(e["code"])) or {}
        try:
            up = float(r.get("limitUp") or 0)
        except (TypeError, ValueError):
            up = 0
        if up and px >= up - 0.005 and lo >= up - 0.005 and hi <= up + 0.005:
            return None, "sealed_limit"
        return {"buy_bar": t, "buy_px": px}, None
    return None, "no_next_minute"


def sell_position(d, pos, stop):
    bars = mn(d).get(sym(pos["code"])) or {}
    win = sorted((t, b) for t, b in bars.items() if "09:30" <= t <= pos["sell_end"])
    sl = pos["buy_px"] * (1 - stop / 100.0)
    if not win:
        r = dr(d).get(sym(pos["code"])) or {}
        try:
            op, cl = float(r.get("open") or 0), float(r.get("close") or 0)
        except (TypeError, ValueError):
            op = cl = 0
        if op <= 0 or cl <= 0:
            raise RuntimeError(f"missing T+1 prices {d} {pos['code']}")
        if op <= sl:
            return {"sell_px": op, "sell_t": "09:30:00", "available": "09:30:00", "why": "T+1低开止损", "fallback": 1}
        return {"sell_px": cl, "sell_t": "15:00:00", "available": "15:00:00", "why": "T+1日线兜底", "fallback": 1}
    t0, b0 = win[0]
    try:
        op0 = float(b0.get("open") or b0.get("close") or 0)
    except (TypeError, ValueError):
        op0 = 0
    if op0 and op0 <= sl:
        return {"sell_px": op0, "sell_t": "09:30:00", "available": "09:30:00", "why": "T+1低开止损", "fallback": 0}
    for t, b in win:
        try:
            lo = float(b.get("low") or b.get("close") or 0)
            op = float(b.get("open") or b.get("close") or 0)
        except (TypeError, ValueError):
            continue
        if lo and lo <= sl:
            sp = min(op, sl) if op else sl
            return {"sell_px": sp, "sell_t": t + ":59", "available": t + ":59", "why": "T+1止损", "fallback": 0}
    t, b = win[-1]
    sp = float(b.get("close") or 0)
    if sp <= 0:
        raise RuntimeError(f"missing cutoff close {d} {pos['code']} {t}")
    return {"sell_px": sp, "sell_t": t + ":59", "available": t + ":59", "why": "T+1档末收盘", "fallback": 0}


def simulate(ds, end, width, stop, selected=None, chain=False):
    cash, pos, rows = 100000.0, None, []
    skipped = collections.Counter()
    final_pre_buy_cash = None
    for i, d in enumerate(ds):
        after = "09:30:00"
        if pos:
            sp = sell_position(d, pos, stop)
            gross = sp["sell_px"] / pos["buy_px"] - 1
            net = sp["sell_px"] * (1 - FEE) / (pos["buy_px"] * (1 + FEE)) - 1
            cash += pos["qty"] * sp["sell_px"] * (1 - FEE)
            rows.append({**pos, "sell_date": d, **sp, "ret_gross": gross * 100, "ret_net": net * 100,
                         "equity": cash, "status": "closed"})
            after = sp["available"]
            pos = None
        ev, bs = bucketed(events(d, end), width)
        candidates = []
        if chain:
            for a, b in bs:
                candidates.extend((a, b, e) for e in ev[a] if e["available_t"] >= after)
                if candidates:
                    break
        else:
            for a, b in bs:
                if a == selected:
                    candidates = [(a, b, e) for e in ev[a] if e["available_t"] >= after]
                    break
        for a, b, e in candidates:
            if e["available_t"] < after:
                continue
            fill, why = next_fill(d, e)
            if not fill:
                skipped[why] += 1
                continue
            qty = int(cash / (fill["buy_px"] * 100)) * 100
            if qty < 100:
                skipped["qty_lt_100"] += 1
                continue
            if i == len(ds) - 1:
                final_pre_buy_cash = cash
            cash -= qty * fill["buy_px"] * (1 + FEE)
            pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"],
                   "new": e["new"], "width": width, "bucket_start": a, "sell_end": b,
                   "signal_t": e["t"], "available_t": e["available_t"], "signal_px": e["px"],
                   **fill, "qty": qty, "source": e["source"]}
            break
    if pos:
        r = dr(ds[-1]).get(sym(pos["code"])) or {}
        close = float(r.get("close") or 0)
        if close <= 0:
            raise RuntimeError(f"missing final close {pos['code']}")
        equity = cash + pos["qty"] * close
        rows.append({**pos, "sell_date": "待下一交易日", "sell_px": close, "sell_t": "待卖",
                     "available": "", "why": "持仓中", "fallback": 0,
                     "ret_gross": (close / pos["buy_px"] - 1) * 100,
                     "ret_net": (close / pos["buy_px"] / (1 + FEE) - 1) * 100,
                     "equity": equity, "status": "open"})
    else:
        equity = cash
    closed_mult = (final_pre_buy_cash / 100000.0) if final_pre_buy_cash is not None else equity / 100000.0
    return {"rows": rows, "equity": equity, "mult": equity / 100000.0,
            "closed_mult": closed_mult, "skipped": dict(skipped)}


def summarize(res, ndays):
    closed = [r for r in res["rows"] if r["status"] == "closed"]
    rets = [r["ret_net"] for r in closed]
    s = sorted(rets)
    n = len(s)
    p10 = s[max(0, int(n * 0.1))] if n else None
    return {"n": n, "open": len(res["rows"]) - n,
            "win": sum(x > 0 for x in rets) / n * 100 if n else None,
            "avg": statistics.fmean(rets) if n else None,
            "med": statistics.median(rets) if n else None,
            "p10": p10, "worst": s[0] if n else None, "best": s[-1] if n else None,
            "mult": res["mult"], "closed_mult": res["closed_mult"],
            "daily_geom": (res["mult"] ** (1 / ndays) - 1) * 100 if res["mult"] > 0 else None,
            "skipped": res["skipped"]}


def f(x, nd=2):
    return "-" if x is None else f"{x:.{nd}f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-10-26")
    ap.add_argument("--end", default="2026-12-02")
    ap.add_argument("--stop", type=float, default=6.0)
    ap.add_argument("--out", default=str(ROOT / "results/live/signal_granularity_20261202"))
    a = ap.parse_args()
    S.load_yaml()
    ds = days(a.start, a.end)
    if len(ds) < 2:
        raise SystemExit("有效交易日不足")
    t0 = time.time()
    prepare(ds, a.end)
    all_results = []
    for width in WIDTHS:
        _, bs = bucketed([], width)
        for start, end in bs:
            res = simulate(ds, a.end, width, a.stop, selected=start)
            all_results.append({"kind": "single", "width": width, "bucket": start,
                                "sell_end": end, **summarize(res, len(ds)), "result": res})
        res = simulate(ds, a.end, width, a.stop, chain=True)
        all_results.append({"kind": "chain", "width": width, "bucket": "首个有信号档",
                            "sell_end": "随买入档", **summarize(res, len(ds)), "result": res})
        print(f"width {width} done {time.time()-t0:.1f}s", flush=True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    serial = []
    with out.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        fields = ["kind", "width", "bucket_start", "sell_end", "buy_date", "sell_date", "code", "name", "sig", "new",
                  "signal_t", "available_t", "buy_bar", "signal_px", "buy_px", "sell_t", "sell_px", "ret_gross", "ret_net",
                  "qty", "equity", "why", "source", "status", "fallback"]
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in all_results:
            for tr in r["result"]["rows"]:
                w.writerow({"kind": r["kind"], **tr})
            serial.append({k: v for k, v in r.items() if k != "result"})
    out.with_suffix(".json").write_text(json.dumps({"version": VERSION, "start": a.start, "end": a.end,
        "days": ds, "stop": a.stop, "visible_lag_s": VISIBLE_LAG_S, "summary": serial}, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# 明天【买入】信号：1/2/3/4/5 分钟档回放", "",
          f"> 窗口 {ds[0]}~{ds[-1]}，{len(ds)} 个交易日；止损 -{a.stop:.1f}%；全仓复利；费用双边各 0.1%。",
          "> 旧信号统一用 signals.jsonl 检测时刻 + 当前买入卡口径；新规则用 3 秒盘口首次触发；可见=检测+9秒。",
          "> 买入=可见后的下一分钟收盘；T+1 在 [09:30, 买入档结束] 先止损/档末收盘卖，再买当天信号。",
          "> 档位从 09:35 起，最后起点早于 09:55；3 分钟最后一档为 09:53~09:56。整分钟封死涨停不假设成交。", "",
          "## 汇总", "",
          "| 粒度 | 类型 | 档位 | 卖出截止 | n | 未卖 | 胜率% | 均净% | 中位% | P10% | 最差% | 期末倍数 | 剔除未卖倍数 | 日均几何% |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in all_results:
        md.append(f"| {r['width']}分钟 | {r['kind']} | {r['bucket']} | {r['sell_end']} | {r['n']} | {r['open']} | {f(r['win'])} | {f(r['avg'])} | {f(r['med'])} | {f(r['p10'])} | {f(r['worst'])} | {r['mult']:.3f}x | {r['closed_mult']:.3f}x | {f(r['daily_geom'])} |")
    md += ["", "## 容错链逐笔", ""]
    for r in [x for x in all_results if x["kind"] == "chain"]:
        md += [f"### {r['width']}分钟链", "", "| 买入日 | 卖出日 | 股票 | 信号 | 新/旧 | 档位 | 信号→可见→买分钟 | 买价 | 卖时 | 卖价 | 净收益% | 资金 | 卖法 |",
               "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for t in r["result"]["rows"]:
            md.append(f"| {t['buy_date']} | {t['sell_date']} | {t['name']}({t['code']}) | {t['sig']} | {'新' if t['new'] else '旧'} | {t['bucket_start']}~{t['sell_end']} | {t['signal_t']}→{t['available_t']}→{t['buy_bar']} | {t['buy_px']:.3f} | {t['sell_t']} | {t['sell_px']:.3f} | {t['ret_net']:+.2f}% | {t['equity']:.0f} | {t['why']} |")
        md.append("")
    out.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")
    print(f"WROTE {out.with_suffix('.md')} / .csv / .json")
    print("CHAIN SUMMARY")
    for r in [x for x in all_results if x["kind"] == "chain"]:
        print(f"{r['width']}m n{r['n']} open{r['open']} win{f(r['win'])}% avg{f(r['avg'])}% mult{r['mult']:.3f}x closed{r['closed_mult']:.3f}x daily{f(r['daily_geom'])}% worst{f(r['worst'])}%")


if __name__ == "__main__":
    main()
