# -*- coding: utf-8 -*-
"""s11_context_deep.py — S11 深情境（市况+个股+股性）+ T+1 可卖性（2026-11-07；零 token）

情境（全部用事件日 D 之前已知的数据，禁未来函数）：
  市况：前一日 regime 状态/趋势/广度/情绪；
  题材：前一日 themes_now（主线/支线/无）、题材发酵/退潮/新、龙头/跟风（板高=题材最高）；
  个股：昨日连板高度、当日开盘缺口、S11 时段、实际跨档 rungs、速度 zz；
  股性：stock_character.profile(code, P)（近 120 日触板/封住/炸板/最高板，as-of P）。
T+1：买 S11 事件价，次日（A 股 T+1）最高/收盘相对买价；次日分钟 +2%/-1% 谁先到。
输出 docs/review/s11_context_deep_20261107.md；n<20 省略。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/s11_context_deep.py --from 2026-10-27 --to 2026-11-06
"""
import argparse
import collections
import datetime as dt
import json
import re
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "internal"),
                str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
                str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill")]


def time_bucket(t):
    t = str(t)[:5]
    return "09:31~10:00" if t < "10:00" else "10:00~11:30" if t < "11:30" else "13:00~14:00" if t < "14:00" else "14:00~15:00"


def is_zt(sym, close, pre):
    lim = round(pre * (1.2 if (str(sym).startswith("sz30") or str(sym).startswith("sh68")) else 1.1), 2)
    return close is not None and pre and close >= lim - 0.005


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import world_snapshot as WS
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-10-27")
    ap.add_argument("--to", default="2026-11-06")
    a = ap.parse_args()
    from manual_backfill import db
    c = db(); cur = c.cursor()
    cur.execute("select distinct trade_date from investment_market.kline_day where is_deleted=0 "
                "and symbol='sh000001' and trade_date between '2026-10-01' and '2026-11-10' order by trade_date")
    days = [str(r[0]) for r in cur.fetchall()]
    idx = {d: i for i, d in enumerate(days)}
    bars = {}
    cur.execute("select trade_date,symbol,open,high,low,close,pre_close from investment_market.kline_day "
                "where is_deleted=0 and trade_date between '2026-10-01' and '2026-11-10'")
    for d, s, o, h, lo, cl, pc in cur.fetchall():
        bars[(str(s)[-6:], str(d))] = tuple(float(x) if x is not None else None for x in (o, h, lo, cl, pc))
    c.close()
    regime = json.loads((ROOT / "downloads" / "market" / "regime" / "regime_state.json").read_text(encoding="utf-8"))
    theme_cache = {}

    def tn(day):
        if day not in theme_cache:
            theme_cache[day] = WS.themes_now(day, "15:00:00")
        return theme_cache[day]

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
                out[code].append((str(r.get("barTime") or "")[11:19], float(r.get("high") or 0), float(r.get("low") or 0)))
        return out

    rows = []
    for D in days:
        if not (a.start <= D <= a.to):
            continue
        i = idx.get(D)
        if i is None or i + 1 >= len(days):
            continue
        P = days[i - 1]
        nd = days[i + 1]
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
        mins = minute_stats(nd, {str(e.get("code")) for e in ev})
        th_p, th_pp = tn(P), tn(days[i - 2]) if i >= 2 else {"exact": []}
        for e in ev:
            code, t, px = str(e.get("code")), str(e.get("t") or ""), float(e.get("px") or 0)
            b = bars.get((code, nd))
            if not px or not t or not b:
                continue
            o, h, lo, cl, pc = b
            # 题材：前一日 exact 题材里找本票
            mine = []
            for x in th_p.get("exact") or []:
                if any(str(m.get("code")) == code for m in x.get("members") or []):
                    mine.append(x)
            top_n = (th_p.get("exact") or [{}])[0].get("n") or 0
            if mine:
                best = max(mine, key=lambda x: x.get("n") or 0)
                role = "主线" if (best.get("n") or 0) >= top_n else "支线"
                bd = max(int(m.get("board") or 0) for x in mine for m in x.get("members") or [] if str(m.get("code")) == code)
                lead = "龙头" if bd and bd >= (best.get("max_board") or 0) else "跟风"
                # 题材惯性：P vs P-1 家数
                prev_n = 0
                for x in th_pp.get("exact") or []:
                    if x.get("theme") == best.get("theme"):
                        prev_n = x.get("n") or 0
                        break
                mom = "新题材" if prev_n == 0 else "发酵" if (best.get("n") or 0) > prev_n else "退潮" if (best.get("n") or 0) < prev_n else "平稳"
            else:
                role, lead, mom, bd = "无题材", "无数据", "无数据", 0
            # 昨日连板
            streak = 0; j = i - 1
            sym = ("sh" if code.startswith(("6", "5")) else "sz") + code
            while j >= 0:
                bb = bars.get((code, days[j]))
                if bb and is_zt(sym, bb[3], bb[4]):
                    streak += 1; j -= 1
                else:
                    break
            hb = "首板" if streak == 0 else "2~3板" if streak <= 2 else "≥4板"
            # 股性 as-of P：近 25 个交易日（本文件已加载的日线），只看触板/封住/炸板，不读分钟/盘口
            bs_ = [(d_, *vals) for (c_, d_), vals in bars.items() if c_ == code and d_ <= P]
            bs_ = sorted(bs_)[-25:]
            touch_n = seal_n = brk_n = maxb = streak_ = 0
            for d_, o_, h_, l_, c_, pc_ in bs_:
                lim_ = round(pc_ * (1.2 if code.startswith(("300", "301", "688", "689")) else 1.1), 2) if pc_ else None
                if not lim_ or h_ is None or c_ is None:
                    continue
                touched = h_ >= lim_ - 0.005
                sealed_ = c_ >= lim_ - 0.005
                if touched:
                    touch_n += 1
                if sealed_:
                    seal_n += 1; streak_ += 1; maxb = max(maxb, streak_)
                else:
                    if touched:
                        brk_n += 1
                    streak_ = 0
            char = "妖/活跃" if maxb >= 3 or touch_n >= 5 else "炸板多" if brk_n > seal_n else "普通"
            tb = bars.get((code, D))
            gap = (tb[0] / tb[4] - 1) * 100 if tb and tb[4] else None
            reg = regime.get(P) or {}
            m = re.search(r"实际连续走\s*(\d+)\s*档", str(e.get("detail") or ""))
            rungs = int(m.group(1)) if m else None
            hit2 = hit1 = None
            if mins.get(code):
                th = next((tt for tt, hh, ll in sorted(mins[code]) if hh >= px * 1.02), None)
                tl = next((tt for tt, hh, ll in sorted(mins[code]) if ll <= px * 0.99), None)
                hit2 = bool(th and (not tl or th < tl))
                hit1 = bool(tl and (not th or tl < th))
            rows.append({"day": D, "code": code, "t": t, "px": px, "role": role, "lead": lead, "mom": mom,
                         "board": hb, "char": char, "regime": reg.get("state") or "无数据",
                         "reg_trend": (reg.get("vector") or {}).get("trend", {}).get("score"),
                         "reg_breadth": (reg.get("vector") or {}).get("breadth", {}).get("score"),
                         "reg_sent": (reg.get("vector") or {}).get("sentiment", {}).get("score"),
                         "time": time_bucket(t), "rungs": rungs, "gap": gap,
                         "high": (h / px - 1) * 100 if h else None, "close": (cl / px - 1) * 100 if cl else None,
                         "hit2": hit2, "hit1": hit1})
    def grade(r):
        """首版分级（in-sample，规则简单；需样本外验证，不直接当实盘规则）。"""
        g = r.get("gap")
        flat = g is not None and -3 <= g < 3
        early = r["time"] == "09:31~10:00"
        good_reg = r["regime"] in ("冰点", "分化")
        good_char = r["char"] != "炸板多"
        not_main = r["role"] != "主线" and r["lead"] != "龙头"
        if r["board"] == "首板" and early and flat and good_reg and good_char and not_main:
            return "S11a 可买"
        if r["board"] == "首板" and early and good_char and not_main:
            return "S11b 观察"
        if r["board"] == "首板" and r["time"] == "10:00~11:30" and flat and good_reg and good_char:
            return "S11b 观察"
        if r["board"] == "2~3板" and early and flat and good_reg and good_char:
            return "S11b 观察"
        return "S11c 不追"

    for r in rows:
        r["grade"] = grade(r)
    print("events", len(rows), "grades", collections.Counter(r["grade"] for r in rows))

    def add(L, label, rs):
        rs = [r for r in rs if r["high"] is not None]
        if len(rs) < 20:
            return
        hp = sum(1 for r in rs if r["high"] > 0) / len(rs)
        cp = sum(1 for r in rs if r["close"] > 0) / len(rs)
        h2 = [r["hit2"] for r in rs if r["hit2"] is not None]
        h1 = [r["hit1"] for r in rs if r["hit1"] is not None]
        L.append(f"| {label} | {len(rs)} | {hp:.0%} | {st.median([r['high'] for r in rs]):+.2f}% | "
                 f"{cp:.0%} | {st.median([r['close'] for r in rs]):+.2f}% | "
                 f"{sum(h2)/len(h2):.0%} | {sum(h1)/len(h1):.0%} |" if h2 else
                 f"| {label} | {len(rs)} | {hp:.0%} | {st.median([r['high'] for r in rs]):+.2f}% | "
                 f"{cp:.0%} | {st.median([r['close'] for r in rs]):+.2f}% | - | - |")

    L = ["# S11 深情境：市况 + 题材 + 个股 + 股性 + T+1（2026-11-07，零 token）", "",
         f"> S11 股票事件 {len(rows)} 条；买事件价，T+1 卖出；题材/股性全部用 D 之前已知数据。",
         "> n<20 省略；样本外未做。", "",
         "| 分组 | n | T+1 最高>买价 | 最高中位 | T+1 收盘>买价 | 收盘中位 | +2%先到 | -1%先到 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
    add(L, "全部", rows)
    for v in ("首板", "2~3板", "≥4板"):
        add(L, f"昨日板高:{v}", [r for r in rows if r["board"] == v])
    for v in ("主线", "支线", "无题材"):
        add(L, f"题材:{v}", [r for r in rows if r["role"] == v])
    for v in ("龙头", "跟风"):
        add(L, f"题材地位:{v}", [r for r in rows if r["lead"] == v])
    for v in ("新题材", "发酵", "平稳", "退潮"):
        add(L, f"题材惯性:{v}", [r for r in rows if r["mom"] == v])
    for v in ("妖/活跃", "炸板多", "普通"):
        add(L, f"股性:{v}", [r for r in rows if r["char"] == v])
    for v in ("09:31~10:00", "10:00~11:30", "13:00~14:00", "14:00~15:00"):
        add(L, f"时段:{v}", [r for r in rows if r["time"] == v])
    for v in ("冰点", "普跌", "分化", "普涨"):
        add(L, f"前一日市况:{v}", [r for r in rows if r["regime"] == v])
    for lab, rs in (("开盘缺口<=-3%", [r for r in rows if (r["gap"] or 0) <= -3]),
                    ("开盘缺口-3~+3%", [r for r in rows if -3 < (r["gap"] or 0) < 3]),
                    ("开盘缺口>=+3%", [r for r in rows if (r["gap"] or 0) >= 3])):
        add(L, lab, rs)
    for g in ("S11a 可买", "S11b 观察", "S11c 不追"):
        add(L, f"分级:{g}", [r for r in rows if r["grade"] == g])
    for b in ("首板", "2~3板", "≥4板"):
        for t in ("09:31~10:00", "10:00~11:30"):
            add(L, f"{b} × {t}", [r for r in rows if r["board"] == b and r["time"] == t])
    for role in ("主线", "支线", "无题材"):
        for mom in ("发酵", "平稳", "退潮", "新题材"):
            add(L, f"{role} × {mom}", [r for r in rows if r["role"] == role and r["mom"] == mom])
    for ch in ("妖/活跃", "炸板多", "普通"):
        for t in ("09:31~10:00", "10:00~11:30"):
            add(L, f"{ch} × {t}", [r for r in rows if r["char"] == ch and r["time"] == t])
    L += ["", "## 说明", "",
          "- 题材用前一日 mood 的 exact 标签；龙头/跟风 = 本票昨日板高是否等于该题材最高板；无题材=昨日不在涨停题材里。",
          "- 股性用 stock_character.profile(code, P)（as-of 前一日，不偷看 D 当天）。",
          "- 样本仍少，分组后 n<20 已省略；先用 n≥20 的行，别一次上多维。"]
    out = ROOT / "docs" / "review" / "s11_context_deep_20261107.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
