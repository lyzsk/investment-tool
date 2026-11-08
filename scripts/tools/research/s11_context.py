# -*- coding: utf-8 -*-
"""s11_context.py — S11 分情境 + T+1 可卖性（2026-11-07；零 token）

样本：11/03~11/06 的 S11 股票事件（剔除转债镜像、同票同日去重）。
情境：题材位置/板高（mood≤t 并集）、时段、事件强度（rungs/zz）、T 日开盘缺口、前一日 regime。
T+1：买在 S11 事件价；次日（A 股 T+1）最高/收盘相对买价；次日盘中 +2% 与 -1% 谁先到（有分钟线时）。
输出 docs/review/s11_context_20261107.md；n<20 只作线索。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/s11_context.py --from 2026-11-03 --to 2026-11-06
"""
import argparse
import collections
import datetime as dt
import gzip
import json
import re
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "internal"),
                str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
                str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill")]


def add_min(t, m):
    return (dt.datetime.strptime(t, "%H:%M:%S") + dt.timedelta(minutes=m)).strftime("%H:%M:%S")


def is_zt(sym, close, pre):
    lim = round(pre * (1.2 if (str(sym).startswith("sz30") or str(sym).startswith("sh68")) else 1.1), 2)
    return close is not None and pre and close >= lim - 0.005


def time_bucket(t):
    t = str(t)[:5]
    return "09:31~10:00" if t < "10:00" else "10:00~11:30" if t < "11:30" else "13:00~14:00" if t < "14:00" else "14:00~15:00"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import world_snapshot as WS
    import signals as SG
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-11-03")
    ap.add_argument("--to", default="2026-11-06")
    a = ap.parse_args()
    from manual_backfill import db
    c = db(); cur = c.cursor()
    cur.execute("select distinct trade_date from investment_market.kline_day where is_deleted=0 "
                "and symbol='sh000001' and trade_date between %s and '2026-11-10' order by trade_date", (a.start,))
    days = [str(r[0]) for r in cur.fetchall()]
    idx = {d: i for i, d in enumerate(days)}
    bars = {}
    cur.execute("select trade_date,symbol,open,high,low,close,pre_close from investment_market.kline_day "
                "where is_deleted=0 and trade_date between %s and '2026-11-10'", (a.start,))
    for d, s, o, h, lo, cl, pc in cur.fetchall():
        bars[(str(s)[-6:], str(d))] = tuple(float(x) if x is not None else None for x in (o, h, lo, cl, pc))
    c.close()
    regime = json.loads((ROOT / "downloads" / "market" / "regime" / "regime_state.json").read_text(encoding="utf-8"))

    def minute_stats(day, codes):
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
            code = str(r.get("symbol") or "")[-6:]
            if code in codes:
                out[code].append((str(r.get("barTime") or "")[11:19], float(r.get("high") or 0),
                                  float(r.get("low") or 0)))
        return out

    rows = []
    for D in days:
        if not (a.start <= D <= a.to):
            continue
        nd = days[idx[D] + 1] if D in idx and idx[D] + 1 < len(days) else None
        ev = []
        seen = set()
        for line in (ROOT / "results" / "_live" / D / "signals.jsonl").open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            code = str(r.get("code") or "")
            if r.get("sig") != "S11" or code.startswith(("11", "12")) or code in seen:
                continue
            seen.add(code)
            ev.append(r)
        mins = minute_stats(nd, {str(e.get("code")) for e in ev}) if nd else {}
        for e in ev:
            code, t, px = str(e.get("code")), str(e.get("t") or ""), float(e.get("px") or 0)
            if not px or not t or not nd:
                continue
            b = bars.get((code, nd))
            if not b:
                continue
            o, h, lo, cl, pc = b
            # 情境用“昨日收盘已知”的题材图（S11 触发时当天 mood 多数还没覆盖到本票）
            pd_ = days[idx[D] - 1] if idx.get(D, 0) > 0 else D
            u = WS.themes_union(pd_, "15:00:00")
            info = (u.get("code") or {}).get(code) or {}
            ths = info.get("themes") or []
            tn = u.get("theme_n") or {}
            top = max(tn.values()) if tn else 0
            mine = max((tn.get(x, 0) for x in ths), default=0)
            role = "主线" if top and mine >= top else ("支线" if ths else "昨日无题材")
            # 昨日板高：从 D-1 往前数连续涨停
            streak = 0
            j = idx[D] - 1
            sym_ = ("sh" if code.startswith(("6", "5")) else "sz") + code
            while j >= 0:
                bb = bars.get((code, days[j]))
                if bb and is_zt(sym_, bb[3], bb[4]):
                    streak += 1
                    j -= 1
                else:
                    break
            hb = "首板" if streak == 0 else "2~3板" if streak <= 2 else "≥4板"
            m = re.search(r"实际连续走\s*(\d+)\s*档", str(e.get("detail") or ""))
            rungs = int(m.group(1)) if m else None
            mz = re.search(r"σ5[^的]*的\s*([\d.]+)\s*倍", str(e.get("detail") or ""))
            zz = float(mz.group(1)) if mz else None
            tb = bars.get((code, D))
            gap = (tb[0] / tb[4] - 1) * 100 if tb and tb[4] else None
            reg = (regime.get(days[idx[D] - 1]) or {}).get("state") if idx.get(D, 0) > 0 else "无数据"
            hit2 = hit1 = None
            if mins.get(code):
                th = next((tt for tt, hh, ll in sorted(mins[code]) if hh >= px * 1.02), None)
                tl = next((tt for tt, hh, ll in sorted(mins[code]) if ll <= px * 0.99), None)
                hit2 = bool(th and (not tl or th < tl))
                hit1 = bool(tl and (not th or tl < th))
            rows.append({"day": D, "code": code, "t": t, "px": px, "role": role, "board": hb,
                         "time": time_bucket(t), "rungs": rungs, "zz": zz, "gap": gap, "regime": reg,
                         "high": (h / px - 1) * 100 if h else None,
                         "close": (cl / px - 1) * 100 if cl else None,
                         "hit2": hit2, "hit1": hit1})
    print("events", len(rows))

    def add(L, label, rs):
        rs = [r for r in rs if r["high"] is not None]
        if len(rs) < 20:
            return
        hp = sum(1 for r in rs if r["high"] > 0) / len(rs)
        cp = sum(1 for r in rs if r["close"] > 0) / len(rs)
        hm = st.median([r["high"] for r in rs])
        cm = st.median([r["close"] for r in rs])
        h2 = [r["hit2"] for r in rs if r["hit2"] is not None]
        h1 = [r["hit1"] for r in rs if r["hit1"] is not None]
        L.append(f"| {label} | {len(rs)} | {hp:.0%} | {hm:+.2f}% | {cp:.0%} | {cm:+.2f}% | "
                 f"{sum(h2)/len(h2):.0%} | {sum(h1)/len(h1):.0%} |" if h2 else
                 f"| {label} | {len(rs)} | {hp:.0%} | {hm:+.2f}% | {cp:.0%} | {cm:+.2f}% | - | - |")

    L = ["# S11 分情境 + T+1 可卖性（2026-11-07，零 token）", "",
         f"> S11 股票事件（剔除转债镜像、同票同日去重）{len(rows)} 条；买在 S11 事件价，T+1 卖出。",
         "> T+1 最高/收盘相对买价；+2%/-1% 先到只用有分钟线的次日。n<20 省略。", "",
         "| 分组 | n | T+1 最高>买价 | 最高中位 | T+1 收盘>买价 | 收盘中位 | +2%先到 | -1%先到 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
    add(L, "全部 S11", rows)
    for v in ("09:31~10:00", "10:00~11:30", "13:00~14:00", "14:00~15:00"):
        add(L, f"时段:{v}", [r for r in rows if r["time"] == v])
    for v in ("主线", "支线", "昨日无题材"):
        add(L, f"昨日题材:{v}", [r for r in rows if r["role"] == v])
    for v in ("首板", "2~3板", "≥4板"):
        add(L, f"板高:{v}", [r for r in rows if r["board"] == v])
    for v in (3, 4):
        add(L, f"实际跨档:{v}" if v == 3 else "实际跨档:≥4", [r for r in rows if (r["rungs"] or 0) == v] if v == 3 else [r for r in rows if (r["rungs"] or 0) >= 4])
    for v in ("冰点", "普跌", "分化", "普涨"):
        add(L, f"前一日市况:{v}", [r for r in rows if r["regime"] == v])
    for lab, rs in (("开盘缺口<=-3%", [r for r in rows if (r["gap"] or 0) <= -3]),
                    ("开盘缺口-3~+3%", [r for r in rows if -3 < (r["gap"] or 0) < 3]),
                    ("开盘缺口>=+3%", [r for r in rows if (r["gap"] or 0) >= 3])):
        add(L, lab, rs)
    # 交叉：题材 × 时段
    for role in ("主线", "支线", "昨日无题材"):
        for tb in ("09:31~10:00", "10:00~11:30"):
            add(L, f"{role} × {tb}", [r for r in rows if r["role"] == role and r["time"] == tb])
    L += ["", "## 说明", "",
          "- 样本仅 4 天，分组后 n 很快 <20；只作线索，不能定规则。",
          "- 题材位置用 mood≤t 并集；T+1 最高是日线极值，不是可成交价；未扣费用/滑点。",
          "- 11/06 事件没有次日，未计入 T+1。"]
    out = ROOT / "docs" / "review" / "s11_context_20261107.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
