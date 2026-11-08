# -*- coding: utf-8 -*-
"""one_day_trip_lhb.py — 一日游第二轮 × 龙虎榜特征（2026-11-07；零 token，只读）

口径（沿用 docs/review/v1_legacy_20261105.md）：
  首板 = 当日涨停且前一日未涨停；
  一日游 = 首板次日未连板；
  第二轮 = 一日游后 3 个交易日内再次涨停。
本脚本在第一版“频率/结果”上接龙虎榜特征：首板当日是否上榜、净买额、净买占成交额。
输出 docs/review/one_day_trip_lhb_20261107.md。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/one_day_trip_lhb.py [--from 2026-01-01] [--to 2026-11-05]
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


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-01-01")
    ap.add_argument("--to", default="2026-11-05")
    a = ap.parse_args()
    import pymysql
    conn = db()
    cur = conn.cursor(pymysql.cursors.SSCursor)
    cur.execute("select trade_date,symbol,close,pre_close from investment_market.kline_day "
                "where is_deleted=0 and trade_date between %s and %s and pre_close>0 and ("
                "symbol like 'sh60%%' or symbol like 'sz00%%' or symbol like 'sz30%%' or symbol like 'sh68%%') "
                "order by trade_date,symbol", (a.start, a.to))
    events, cur_zt, prev_zt = [], set(), set()
    day = None
    for d, sym, cl, pc in cur:
        d = str(d)
        if d != day:
            prev_zt, cur_zt, day = cur_zt, set(), d
        cl, pc = float(cl) if cl is not None else None, float(pc) if pc is not None else None
        code = str(sym)[-6:]
        if is_zt(str(sym), cl, pc):
            cur_zt.add(code)
            if code not in prev_zt:
                events.append((d, code, str(sym)))
    cur.close()
    conn.close()
    print("first boards", len(events), "days", len({e[0] for e in events}))

    # 取事件票的日线，评估次日/3 日内
    conn = db()
    cur = conn.cursor()
    codes = sorted({e[1] for e in events})
    rows = {}
    for i in range(0, len(codes), 500):
        chunk = codes[i:i + 500]
        q = ("select trade_date,symbol,close,pre_close from investment_market.kline_day "
             "where is_deleted=0 and trade_date between %s and %s and right(symbol,6) in (" + ",".join(["%s"] * len(chunk)) + ")")
        cur.execute(q, (a.start, a.to, *chunk))
        for d, sym, cl, pc in cur.fetchall():
            rows[(str(sym)[-6:], str(d))] = (float(cl) if cl is not None else None,
                                             float(pc) if pc is not None else None, str(sym))
    all_days = sorted({d for _, d, _ in events} | {k[1] for k in rows})
    idx = {d: i for i, d in enumerate(all_days)}

    # 龙虎榜
    lhb = {}
    for i in range(0, len(codes), 500):
        chunk = codes[i:i + 500]
        q = ("select code,trade_date,net_amt,deal_net_ratio,reason from investment_market.lhb_stock "
             "where is_deleted=0 and trade_date between %s and %s and code in (" + ",".join(["%s"] * len(chunk)) + ")")
        cur.execute(q, (a.start, a.to, *chunk))
        for code, d, net, ratio, reason in cur.fetchall():
            lhb[(str(code), str(d))] = (float(net or 0), float(ratio or 0), reason or "")
    cur.close()
    conn.close()

    trips = []
    for d, code, sym in events:
        i = idx.get(d)
        if i is None or i + 1 >= len(all_days):
            continue
        nd = all_days[i + 1]
        r1 = rows.get((code, nd))
        if not r1:
            continue
        if is_zt(sym, r1[0], r1[1]):
            continue  # 次日连板，不是一日游
        second = False
        for nd2 in all_days[i + 2:i + 5]:
            r2 = rows.get((code, nd2))
            if r2 and is_zt(sym, r2[0], r2[1]):
                second = True
                break
        net, ratio, reason = lhb.get((code, d), (None, None, ""))
        trips.append({"day": d, "code": code, "second": second, "lhb": net is not None,
                      "net": net, "ratio": ratio, "reason": reason})
    print("one-day trips", len(trips), "second", sum(t["second"] for t in trips))

    def rate(rows_):
        n = len(rows_)
        return (sum(r["second"] for r in rows_) / n if n else None), n

    groups = {
        "全部一日游": trips,
        "首板当日上龙虎榜": [r for r in trips if r["lhb"]],
        "未上龙虎榜": [r for r in trips if not r["lhb"]],
        "上榜且净买>0": [r for r in trips if r["lhb"] and (r["net"] or 0) > 0],
        "上榜且净买<=0": [r for r in trips if r["lhb"] and (r["net"] or 0) <= 0],
        "净买占成交额>=5%": [r for r in trips if r["lhb"] and (r["ratio"] or 0) >= 5],
        "净买占成交额<5%": [r for r in trips if r["lhb"] and (r["ratio"] or 0) < 5],
    }
    L = ["# 一日游第二轮 × 龙虎榜特征（2026-11-07，零 token）", "",
         f"> 范围 {a.start}~{a.to}；首板 {len(events)} 次，一日游 {len(trips)} 次。口径同 `v1_legacy_20261105.md`。", "",
         "| 分组 | n | 3 日内第二轮率 |", "|---|---:|---:|"]
    for k, v in groups.items():
        r, n = rate(v)
        L.append(f"| {k} | {n} | {'-' if r is None else f'{r:.1%}'} |")
    L += ["", "## 不自信点", "",
          "- 龙虎榜只覆盖首板当日上榜的票；未上榜不等于没有游资。",
          "- 未复权异常、ST/次新未剔除；首板/一日游按 10%/20% 机械判。",
          "- 只做单特征，不是可交易策略；第二轮是事后才知道的。"]
    out = ROOT / "docs" / "review" / "one_day_trip_lhb_20261107.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
