# -*- coding: utf-8 -*-
"""one_day_trip_t1.py — 一日游 · 龙虎榜/游资/情境分层 + T+1 可卖性（2026-11-07；零 token）

时点（A 股 T+1，禁未来函数）：
  T   首板日；收盘后才有龙虎榜（lhb_stock / lhb_seat）。
  T+1 一日游日（未连板）。两种可交易买点：
      E_open  = T+1 开盘买（LHB 已知，买在次日开盘）
      E_close = T+1 收盘买（一日游已确认，买在收盘）
  T+2 第一个可卖日：卖在 T+2 最高/收盘；看相对买价的收益。
  * 不能用 T 日 LHB 买 T 日收盘（LHB 盘后才公布）。
输出 docs/review/one_day_trip_t1_20261107.md；分组 n<20 只作线索。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/one_day_trip_t1.py [--from 2026-01-01] [--to 2026-11-05]
"""
import argparse
import collections
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"))


def db():
    import manual_backfill as mb
    return mb.db()


def lim(sym, pre):
    return round(pre * (1.2 if (sym.startswith("sz30") or sym.startswith("sh68")) else 1.1), 2)


def is_zt(sym, close, pre):
    return close is not None and pre and close >= lim(sym, pre) - 0.005


def load_days(start, end):
    c = db(); cur = c.cursor()
    cur.execute("select distinct trade_date from investment_market.kline_day where is_deleted=0 "
                "and symbol='sh000001' and trade_date between %s and %s order by trade_date", (start, end))
    days = [str(r[0]) for r in cur.fetchall()]
    c.close()
    return days


def scan_first_boards(start, end):
    import pymysql
    c = db(); cur = c.cursor(pymysql.cursors.SSCursor)
    cur.execute("select trade_date,symbol,close,pre_close from investment_market.kline_day "
                "where is_deleted=0 and trade_date between %s and %s and pre_close>0 and ("
                "symbol like 'sh60%%' or symbol like 'sz00%%' or symbol like 'sz30%%' or symbol like 'sh68%%') "
                "order by trade_date,symbol", (start, end))
    events, cur_zt, prev_zt, day = [], set(), set(), None
    for d, sym, cl, pc in cur:
        d = str(d)
        if d != day:
            prev_zt, cur_zt, day = cur_zt, set(), d
        cl = float(cl) if cl is not None else None
        pc = float(pc) if pc is not None else None
        code = str(sym)[-6:]
        if is_zt(str(sym), cl, pc):
            cur_zt.add(code)
            if code not in prev_zt:
                events.append((d, code, str(sym)))
    cur.close(); c.close()
    return events


def load_bars(codes, start, end):
    c = db(); cur = c.cursor()
    out = {}
    for i in range(0, len(codes), 500):
        chunk = codes[i:i + 500]
        q = ("select trade_date,symbol,open,high,low,close,pre_close from investment_market.kline_day "
             "where is_deleted=0 and trade_date between %s and %s and right(symbol,6) in ("
             + ",".join(["%s"] * len(chunk)) + ")")
        cur.execute(q, (start, end, *chunk))
        for d, sym, o, h, lo, cl, pc in cur.fetchall():
            out[(str(sym)[-6:], str(d))] = tuple(float(x) if x is not None else None for x in (o, h, lo, cl, pc))
    c.close()
    return out


def load_lhb(codes, start, end):
    c = db(); cur = c.cursor()
    stock, seats = {}, collections.defaultdict(list)
    for i in range(0, len(codes), 500):
        chunk = codes[i:i + 500]
        ph = ",".join(["%s"] * len(chunk))
        cur.execute(f"select code,trade_date,net_amt,deal_net_ratio,reason from investment_market.lhb_stock "
                    f"where is_deleted=0 and trade_date between %s and %s and code in ({ph})",
                    (start, end, *chunk))
        for code, d, net, ratio, reason in cur.fetchall():
            stock[(str(code), str(d))] = (float(net or 0), float(ratio or 0), reason or "")
        cur.execute(f"select code,trade_date,dept_code,dept_name,direction,net_amt,is_institution,youzi_alias "
                    f"from investment_market.lhb_seat where is_deleted=0 and trade_date between %s and %s and code in ({ph})",
                    (start, end, *chunk))
        for row in cur.fetchall():
            seats[(str(row[0]), str(row[1]))].append(row)
    c.close()
    return stock, seats


def load_industries():
    c = db(); cur = c.cursor()
    cur.execute("select code,l2_name from investment_market.stock_industry where is_deleted=0 "
                "and classification='SW' and version='SW2021' and l2_name is not null order by in_date")
    out = {}
    for code, l2 in cur.fetchall():
        if code and l2:
            out[str(code)] = str(l2)
    c.close()
    return out


def load_minutes(day, codes):
    out = collections.defaultdict(list)
    f = ROOT / "downloads" / "market" / day / "kline_minute_live.jsonl"
    if not f.exists():
        f = ROOT / "downloads" / "market" / day / "kline_minute.jsonl"
    if not f.exists():
        return out
    for line in f.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        c = str(r.get("symbol") or "")[-6:]
        if c in codes:
            out[c].append((str(r.get("barTime") or "")[11:19], float(r.get("high") or 0), float(r.get("low") or 0)))
    return out


def seat_summary(rows, style):
    """rows = lhb_seat rows for one (code, day)"""
    youzi_net = 0.0
    youzi_names = set()
    inst_net = 0.0
    style_net = collections.defaultdict(float)
    for _, _, dept_code, dept_name, direction, net, is_inst, alias in rows:
        net = float(net or 0)
        if alias:
            youzi_net += net
            youzi_names.add(alias)
        if is_inst:
            inst_net += net
        txt = style.get(f"C:{dept_code}") or style.get(str(dept_name)) or ""
        for key, word in (("打板", "打板"), ("低吸", "低吸"), ("一日游", "一日游"), ("机构", "机构"), ("拉萨", "拉萨")):
            if word in txt:
                style_net[key] += net
    return {"has_youzi": bool(youzi_names), "youzi_net": youzi_net, "youzi_n": len(youzi_names),
            "inst_net": inst_net, **{f"style_{k}": v for k, v in style_net.items()}}


def bucket(x, cuts, labels):
    if x is None:
        return "无数据"
    for c, lab in zip(cuts, labels):
        if x < c:
            return lab
    return labels[-1]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-01-01")
    ap.add_argument("--to", default="2026-11-05")
    a = ap.parse_args()
    days = load_days(a.start, "2026-11-10")
    idx = {d: i for i, d in enumerate(days)}
    first = scan_first_boards(a.start, a.to)
    codes = sorted({c for _, c, _ in first})
    print("first boards", len(first), "codes", len(codes))
    bars = load_bars(codes, a.start, "2026-11-10")
    lhb_stock, lhb_seats = load_lhb(codes, a.start, a.to)
    ind = load_industries()
    style = json.loads((ROOT / "scripts" / "services" / "lhb" / "internal" / "seat_style.json").read_text(encoding="utf-8")).get("style") or {}
    regime = json.loads((ROOT / "downloads" / "market" / "regime" / "regime_state.json").read_text(encoding="utf-8"))
    # industry concentration per day among first boards
    day_ind = collections.defaultdict(collections.Counter)
    for d, c, _ in first:
        if c in ind:
            day_ind[d][ind[c]] += 1
    trips = []
    for d, code, sym in first:
        i = idx.get(d)
        if i is None or i + 2 >= len(days):
            continue
        t1, t2 = days[i + 1], days[i + 2]
        r1, r2 = bars.get((code, t1)), bars.get((code, t2))
        if not r1 or not r2:
            continue
        # r = (open, high, low, close, pre_close)
        if is_zt(sym, r1[3], r1[4]):
            continue  # T+1 连板，不是一日游
        lh = lhb_stock.get((code, d))
        ss = seat_summary(lhb_seats.get((code, d), []), style)
        my_ind = ind.get(code)
        cnt = day_ind[d]
        role = "无题材"
        if my_ind and cnt:
            role = "主线" if cnt[my_ind] == max(cnt.values()) and cnt[my_ind] >= 2 else "支线"
        reg = (regime.get(d) or {}).get("state") or "无数据"
        trip = {"day": d, "t1": t1, "t2": t2, "code": code, "role": role, "regime": reg,
                "lhb": bool(lh), "net": lh[0] if lh else None, "ratio": lh[1] if lh else None,
                **ss,
                "t1_gap": (r1[0] / r1[4] - 1) * 100 if r1[4] else None,
                "t1_close_pct": (r1[3] / r1[4] - 1) * 100 if r1[4] else None}
        for ent, buy in (("E_open", r1[0]), ("E_close", r1[3])):
            if not buy:
                continue
            trip[f"{ent}_buy"] = buy
            trip[f"{ent}_high"] = (r2[1] / buy - 1) * 100
            trip[f"{ent}_close"] = (r2[3] / buy - 1) * 100
            trip[f"{ent}_low"] = (r2[2] / buy - 1) * 100
        trips.append(trip)
    print("one-day trips with T+1/T+2", len(trips))

    # T+2 分钟 +2%/-1% 先到（只有分钟线覆盖的 T+2 才算）
    t2codes = collections.defaultdict(set)
    for t in trips:
        t2codes[t["t2"]].add(t["code"])
    mcache = {d: load_minutes(d, codes_) for d, codes_ in t2codes.items()}
    mhit = {"E_open": [0, 0], "E_close": [0, 0]}
    mtotal = 0
    for t in trips:
        bs = mcache.get(t["t2"], {}).get(t["code"]) or []
        if not bs:
            continue
        mtotal += 1
        for ent in ("E_open", "E_close"):
            buy = t.get(f"{ent}_buy")
            if not buy:
                continue
            th = next((tt for tt, h, l in sorted(bs) if h >= buy * 1.02), None)
            tl = next((tt for tt, h, l in sorted(bs) if l <= buy * 0.99), None)
            if th and (not tl or th < tl):
                mhit[ent][0] += 1
            if tl and (not th or tl < th):
                mhit[ent][1] += 1
    def stats(rows, key):
        vals = [r[key] for r in rows if r.get(key) is not None]
        if not vals:
            return None
        return {"n": len(vals), "high_pos": sum(1 for x in vals if x > 0) / len(vals),
                "high_med": st.median(vals), "close_pos": sum(1 for r in rows if (r.get(key.replace("_high", "_close")) or 0) > 0) / len(vals),
                "close_med": st.median([r[key.replace("_high", "_close")] for r in rows if r.get(key.replace("_high", "_close")) is not None])}

    def add(L, label, rows):
        for ent in ("E_open", "E_close"):
            s = stats(rows, f"{ent}_high")
            if s and s["n"] >= 20:
                L.append(f"| {label} | {ent} | {s['n']} | {s['high_pos']:.0%} | {s['high_med']:+.2f}% | {s['close_pos']:.0%} | {s['close_med']:+.2f}% |")

    L = ["# 一日游 · 龙虎榜/游资/情境分层 + T+1 可卖性（2026-11-07，零 token）", "",
         f"> 范围 {a.start}~{a.to}；首板 {len(first)}，有 T+1/T+2 的一日游 {len(trips)}。",
         "> 时点：T 首板，T+1 一日游日买入（E_open=T+1 开盘 / E_close=T+1 收盘），T+2 第一个可卖日卖在最高/收盘。",
         "> 龙虎榜 T 日盘后才公布，不能用它买 T 日收盘。", "",
         "| 分组 | 买点 | n | T+2 最高>买价 | 最高中位 | T+2 收盘>买价 | 收盘中位 |",
         "|---|---|---:|---:|---:|---:|---:|"]
    add(L, "全部一日游", trips)
    add(L, "首板当日上龙虎榜", [r for r in trips if r["lhb"]])
    add(L, "未上龙虎榜", [r for r in trips if not r["lhb"]])
    add(L, "有知名游资", [r for r in trips if r["has_youzi"]])
    add(L, "无知名游资", [r for r in trips if not r["has_youzi"]])
    add(L, "知名游资净买>0", [r for r in trips if r["has_youzi"] and r["youzi_net"] > 0])
    add(L, "净买占比>=5%", [r for r in trips if r["lhb"] and (r["ratio"] or 0) >= 5])
    for k in ("打板", "低吸", "一日游", "机构", "拉萨"):
        add(L, f"席位风格:{k}净买>0", [r for r in trips if r.get(f"style_{k}", 0) > 0])
    for role in ("主线", "支线", "无题材"):
        add(L, f"题材位置:{role}", [r for r in trips if r["role"] == role])
    for reg in ("冰点", "普跌", "分化", "普涨"):
        add(L, f"当日市况:{reg}", [r for r in trips if r["regime"] == reg])
    for lab, rows in (("T+1 低开<=-3%", [r for r in trips if (r["t1_gap"] or 0) <= -3]),
                      ("T+1 平开(-3~+3%)", [r for r in trips if -3 < (r["t1_gap"] or 0) < 3]),
                      ("T+1 高开>=+3%", [r for r in trips if (r["t1_gap"] or 0) >= 3])):
        add(L, lab, rows)
    # 交叉：游资 × 题材位置
    for role in ("主线", "支线", "无题材"):
        add(L, f"有知名游资 × {role}", [r for r in trips if r["has_youzi"] and r["role"] == role])
        add(L, f"无知名游资 × {role}", [r for r in trips if not r["has_youzi"] and r["role"] == role])
    if mtotal:
        L += ["", f"## T+2 分钟 +2%/-1% 先到（有分钟线的 T+2，n={mtotal}）", "",
              "| 买点 | +2%先到 | -1%先到 |", "|---|---:|---:|"]
        for ent in ("E_open", "E_close"):
            L.append(f"| {ent} | {mhit[ent][0]/mtotal:.0%} | {mhit[ent][1]/mtotal:.0%} |")
    L += ["", "## 说明", "",
          "- 龙虎榜/席位只覆盖上榜票；未上榜 ≠ 没有游资。",
          "- T+2 最高价是日线极值，不是可成交价；未扣费用/滑点/涨跌停排队。",
          "- 首板/一日游按 10%/20% 机械判；ST/次新未剔除；题材位置用 SW2021 二级行业代理（历史 mood 不足）。",
          "- n<20 的行已省略；分组越多越容易过拟合，先用前两维，别一次上六维。"]
    out = ROOT / "docs" / "review" / "one_day_trip_t1_20261107.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
