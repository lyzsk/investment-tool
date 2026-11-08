# -*- coding: utf-8 -*-
"""t1_exit.py — 所有 signal 的 T+1 可卖性: 竞价/开盘段/全天高点/条件单触发(11/8 精进, 零 token)

用户 11/7 纠正: T 日买入, T+1 要的是"有高点能卖", 收盘价没有意义。
用户 11/8 纠正: 不要只跑 S11, 所有 signal 都要逐一看; 上午盘从竞价开始拆细。

主指标:
  竞价高开    T+1 第一根分钟 open / 买入价 - 1(09:30 开盘价; 竞价段数据在 call_auction, 下一步接)
  开盘 5/15/30 分钟最高 / 买入价 - 1
  10 段: 09:30-09:35 / 09:35-09:45 / 09:45-10:00 / 10:00-10:30 / 10:30-11:00 /
         11:00-11:30 / 13:00-13:30 / 13:30-14:00 / 14:00-14:30 / 14:30-14:57
  条件单     挂 +1%/+2%/+3% 限价卖, 触发率 + 中位触发时间; 挂 -1% 止损的触发率
  对手盘     形态(冲高回落/深V/跳水/单边上涨/横盘) + +2%/-1% 谁先到
  卖出型信号 额外算卖后 T+1 最低/收盘/最高(卖后继续跌 = 卖对了)

用法:
  python t1_exit.py --sig all --from 2026-10-19 --to 2026-11-06   # 所有信号, 每组一份文件
  python t1_exit.py --sig S11 --from 2026-10-19 --to 2026-11-06
"""
import argparse
import collections
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
sys.path.insert(0, str(ROOT / "scripts" / "engine" / "decide"))
import opponent_model as OM  # noqa: E402

LIVE = ROOT / "results" / "_live"
MKT = ROOT / "downloads" / "market"
DAILY = ROOT / "downloads" / "quotes" / "daily"
MPATH = ROOT / "downloads" / "quotes" / "stock" / "minute_path"
OUT = ROOT / "results" / "_live" / "t1_exit.json"
TARGETS = (1.0, 2.0, 3.0)
SELL_SIGS = {"S4a", "S5", "S13", "S15", "S16", "S18", "S20"}


def trade_days():
    """从 regime_state.json 取交易日; 没有就扫 market 目录"""
    try:
        j = json.loads((MKT / "regime" / "regime_state.json").read_text(encoding="utf-8"))
        return sorted(j)
    except (OSError, ValueError):
        return sorted(d.name for d in MKT.glob("20*") if d.is_dir() and (d / "mood.jsonl").exists())


def load_daily(code):
    p = DAILY / f"{code}.json"
    if not p.exists():
        return {}
    try:
        j = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {x["d"]: x for x in (j.get("klines") or []) if x.get("d") and x.get("c")}


def load_minutes(day, codes):
    """→ {code: [(t, o,h,l,c)]}; 没有分钟数据 = 不出现"""
    out = collections.defaultdict(list)
    for name in ("kline_minute_live.jsonl", "kline_minute.jsonl"):
        p = MKT / day / name
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            c = str(r.get("symbol") or "")[-6:]
            if c not in codes:
                continue
            t = str(r.get("barTime") or "")[11:19]
            try:
                out[c].append((t, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])))
            except (KeyError, TypeError, ValueError):
                continue
        if out:
            break
    if out:
        for c in out:
            out[c].sort()
        return out
    p = MPATH / f"{day}.jsonl"
    if not p.exists():
        return out
    for line in p.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        c = str(r.get("code") or "")
        if c not in codes:
            continue
        ps = r.get("p") or []
        # minute_path 只有分钟收盘; 用 p 当 close, high/low 同价(近似, 标注 src)
        out[c] = [("09:%02d" % (30 + i), x, x, x, x) for i, x in enumerate(ps) if x]
    return out


def _max_until(bars, hhmm):
    v = [b[2] for b in bars if b[0] <= hhmm]
    return max(v) if v else None


def _first_hit(bars, target):
    for i, b in enumerate(bars):
        if b[2] >= target - 1e-9:
            return i
    return None


def _first_low(bars, target):
    for i, b in enumerate(bars):
        if b[3] <= target + 1e-9:
            return i
    return None


def stats(vals):
    v = [x for x in vals if x is not None]
    if not v:
        return None
    v.sort()
    n = len(v)
    return {"n": n, "中位": round(st.median(v), 2), "均值": round(st.fmean(v), 2),
            "P10": round(v[max(0, n // 10)], 2), "P90": round(v[min(n - 1, n * 9 // 10)], 2),
            ">0比例": round(sum(1 for x in v if x > 0) / n, 3)}


# 用户 11/8: 上午盘从竞价开始拆细, 但分钟数据从 09:30 起; 先按 A 股早盘节奏拆 10 段
SEGMENTS = (
    ("open_first", "09:30:00", "09:35:00"),    # 第一波
    ("open_pull", "09:35:00", "09:45:00"),     # 回踩/二次
    ("open_settle", "09:45:00", "10:00:00"),   # 定型
    ("am_mid", "10:00:00", "10:30:00"),
    ("am_late", "10:30:00", "11:00:00"),
    ("am_close", "11:00:00", "11:30:00"),      # 午前
    ("pm_early", "13:00:00", "13:30:00"),
    ("pm_mid", "13:30:00", "14:00:00"),
    ("tail_early", "14:00:00", "14:30:00"),
    ("tail_late", "14:30:00", "14:57:00"),
)
BIG = (("open_period", "09:30:00", "10:00:00"), ("am", "10:00:00", "11:30:00"),
       ("pm", "13:00:00", "14:00:00"), ("tail", "14:00:00", "14:57:00"))


def t1_row(bars, entry, lim=None):
    if not bars or not entry:
        return None
    o = bars[0][1]
    row = {
        "auction_gap": round((o / entry - 1) * 100, 2),
        "open5_high": None, "open15_high": None, "open30_high": None, "day_high": None,
        "close": round((bars[-1][4] / entry - 1) * 100, 2),
        "post_low": round((min(b[3] for b in bars) / entry - 1) * 100, 2),   # 卖出型: 卖后最低
        "first_min": bars[0][0],
        "limit": lim,   # 10/20/30cm; 用户 11/8: 固定 2% 止盈对 20cm 容易卖飞
    }
    for key, hhmm in (("open5_high", "09:36:00"), ("open15_high", "09:46:00"), ("open30_high", "10:01:00")):
        m = _max_until(bars, hhmm)
        if m:
            row[key] = round((m / entry - 1) * 100, 2)
    row["day_high"] = round((max(b[2] for b in bars) / entry - 1) * 100, 2)
    # 时段最高(用户 11/8: 上午盘从竞价开始拆细; 分钟数据从 09:30 起, 竞价段只作占位)
    for name, s, e in SEGMENTS + BIG:
        seg = [b for b in bars if s <= b[0] < e]
        row[f"{name}_high"] = round((max(b[2] for b in seg) / entry - 1) * 100, 2) if seg else None
        row[f"{name}_n"] = len(seg)
    for x in TARGETS:
        i = _first_hit(bars, entry * (1 + x / 100))
        row[f"hit{x:g}"] = None if i is None else i
        row[f"hit{x:g}_t"] = None if i is None else bars[i][0]
    i = _first_low(bars, entry * 0.99)
    row["hit_-1"] = None if i is None else i
    row["hit_-1_t"] = None if i is None else bars[i][0]
    # 动态止盈/止损(按涨跌幅上限的比例): 10cm → 2%/3%, 20cm → 4%/6%, 30cm → 6%/9%; 止损 10%/15%
    if lim:
        for frac in (0.2, 0.3):
            x = lim * frac
            i = _first_hit(bars, entry * (1 + x / 100))
            row[f"hit_lim{int(frac * 100)}"] = {"x": round(x, 2), "i": None if i is None else i}
        for frac in (0.1, 0.15):
            x = lim * frac
            i = _first_low(bars, entry * (1 - x / 100))
            row[f"stop_lim{int(frac * 100)}"] = {"x": round(x, 2), "i": None if i is None else i}
    h = OM.hint(bars, entry)   # 对手盘机械行为: 形态 + +2%/-1% 谁先到
    row["pattern"] = h["pattern"] if h else None
    row["order"] = h["order"] if h else None
    return row


def _dyn(rows, key_prefix, is_hit):
    """动态止盈/止损触发率; key_prefix = hit_lim20 / stop_lim10 ..."""
    hit = [r[key_prefix]["i"] for r in rows if r.get(key_prefix) and r[key_prefix].get("i") is not None]
    xs = [r[key_prefix]["x"] for r in rows if r.get(key_prefix)]
    return {"rate": round(len(hit) / len(rows), 3) if rows else None,
            "median_min": st.median(hit) if hit else None,
            "x_median": st.median(xs) if xs else None}


def _core(rows):
    out = {"n": len(rows),
           "auction_gap": stats([r["auction_gap"] for r in rows]),
           "open5_high": stats([r["open5_high"] for r in rows]),
           "open15_high": stats([r["open15_high"] for r in rows]),
           "open30_high": stats([r["open30_high"] for r in rows]),
           "day_high": stats([r["day_high"] for r in rows]),
           "close": stats([r["close"] for r in rows]),
           "trigger": {}}
    for name, _, _ in SEGMENTS + BIG:
        out[f"{name}_high"] = stats([r.get(f"{name}_high") for r in rows])
        out[f"{name}_+2%"] = round(sum(1 for r in rows if (r.get(f"{name}_high") or -99) >= 2) / len(rows), 3) if rows else None
    out["behavior"] = dict(collections.Counter(r.get("pattern") for r in rows if r.get("pattern")))
    out["order"] = dict(collections.Counter(r.get("order") for r in rows if r.get("order")))
    for label, segs in (("day_high_segment", SEGMENTS), ("day_high_big", BIG)):
        segc = collections.Counter()
        for r in rows:
            best = max(segs, key=lambda s: (r.get(f"{s[0]}_high") if r.get(f"{s[0]}_high") is not None else -99))
            segc[best[0]] += 1
        out[label] = dict(segc)
    for x in TARGETS:
        hit = [r[f"hit{x:g}"] for r in rows if r.get(f"hit{x:g}") is not None]
        out["trigger"][f"+{x:g}%"] = {"rate": round(len(hit) / len(rows), 3) if rows else None,
                                       "median_min": st.median(hit) if hit else None}
    hit = [r["hit_-1"] for r in rows if r.get("hit_-1") is not None]
    out["trigger"]["-1%"] = {"rate": round(len(hit) / len(rows), 3) if rows else None,
                             "median_min": st.median(hit) if hit else None}
    # 动态止盈/止损: 10cm → 2%/3% 止盈, 1%/1.5% 止损; 20cm → 4%/6%, 2%/3%; 30cm → 6%/9%, 3%/4.5%
    for frac in (20, 30):
        out[f"dynamic_tp{frac}"] = _dyn(rows, f"hit_lim{frac}", True)
    for frac in (10, 15):
        out[f"dynamic_sl{frac}"] = _dyn(rows, f"stop_lim{frac}", False)
    return out


def summarize(rows, sig, start, end):
    """一组 rows → 一份统计; 卖出型信号额外给卖后跌幅; 按 10/20/30cm 分组"""
    out = {"sig": sig, "from": start, "to": end, "side": "sell" if sig in SELL_SIGS else "buy"}
    out.update(_core(rows))
    groups = collections.defaultdict(list)
    for r in rows:
        if r.get("limit") in (10, 20, 30):
            groups[r["limit"]].append(r)
    if len(groups) > 1:
        out["by_limit"] = {str(k): _core(v) for k, v in groups.items()}
    if sig in SELL_SIGS:   # 卖出型: 卖后继续跌 = 卖对了
        out["sell_after"] = {"low": stats([r.get("post_low") for r in rows]),
                             "close": stats([r.get("close") for r in rows]),
                             "high": stats([r.get("day_high") for r in rows])}
    return out


def write_out(out, sig):
    p = OUT.with_name(f"t1_exit_{sig}.json")
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--sig", default="all")
    ap.add_argument("--from", dest="start", default="2026-10-19")
    ap.add_argument("--to", dest="end", default="2026-11-06")
    a = ap.parse_args()
    days = trade_days()
    nd = {d: days[i + 1] for i, d in enumerate(days[:-1])}
    rows = []
    for D in days:
        if not (a.start <= D <= a.end):
            continue
        f = LIVE / D / "signals.jsonl"
        if not f.exists():
            continue
        evs = []
        for line in f.open(encoding="utf-8"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if a.sig != "all" and e.get("sig") != a.sig:
                continue
            if str(e.get("code", ""))[:2] in ("11", "12"):
                continue
            evs.append(e)
        if not evs:
            continue
        nday = nd.get(D)
        if not nday:
            continue
        mins = load_minutes(nday, {str(e["code"]) for e in evs})
        for e in evs:
            code, t, px = str(e["code"]), str(e.get("t") or ""), float(e.get("px") or 0)
            bars = [b for b in mins.get(code, []) if b[0] >= "09:30:00"]
            r = t1_row(bars, px, e.get("lim"))
            if not r:
                continue
            rows.append({"D": D, "T1": nday, "code": code, "t": t, "px": px, "sig": e.get("sig"), **r})

    if a.sig == "all":
        groups = collections.defaultdict(list)
        for r in rows:
            groups[r["sig"]].append(r)
        for sig, rs in sorted(groups.items()):
            write_out(summarize(rs, sig, a.start, a.end), sig)
        out = summarize(rows, "all", a.start, a.end)
        write_out(out, "all")
        # 对比表
        print(f"{'sig':7}{'n':>6}{'竞价':>8}{'开盘5':>8}{'开30':>8}{'全天':>8}{'+2%':>7}{'-1%':>7}{'只-1%':>8}{'只+2%':>8}")
        for sig, rs in sorted(groups.items()):
            o = summarize(rs, sig, a.start, a.end)
            n = o["n"]
            def g(k, f="中位"):
                return (o.get(k) or {}).get(f)
            od = o.get("order") or {}
            print(f"{sig:7}{n:>6}{(g('auction_gap') if g('auction_gap') is not None else 0):>8.1f}"
                  f"{(g('open5_high') if g('open5_high') is not None else 0):>8.1f}"
                  f"{(g('open30_high') if g('open30_high') is not None else 0):>8.1f}"
                  f"{(g('day_high') if g('day_high') is not None else 0):>8.1f}"
                  f"{(o['trigger'].get('+2%',{}).get('rate') or 0):>7.2f}"
                  f"{(o['trigger'].get('-1%',{}).get('rate') or 0):>7.2f}"
                  f"{(od.get('只到-1%',0)/n if n else 0):>8.2f}"
                  f"{(od.get('只到+2%',0)/n if n else 0):>8.2f}")
        print(f"\n[written] {OUT.parent}/t1_exit_<sig>.json + t1_exit_all.json  total={len(rows)}")
    else:
        out = summarize(rows, a.sig, a.start, a.end)
        p = write_out(out, a.sig)
        print(f"[written] {p}")
        print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
