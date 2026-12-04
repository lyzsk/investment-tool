# -*- coding: utf-8 -*-
"""name_cohort_fill_20261203.py — "名字辈主线"信号（零 token）。

案例（用户 12/03 晚）：10/26–10/28 yang 字辈（九阳股份绕异动高标接力 + 百洋股份竞价弹簧补涨）、
11/06 东方系（东方海洋最高标）。弱市资金抱团"同字/同音"股票。
做法：
  1) 股票名生成标签：单字 + 两字词 + 同音归并（阳/洋/杨/羊/扬→YANG）；
  2) 每日最强字辈 = 近 3 日涨停次数合计≥3 且近 3 日平均涨幅最高；
  3) 候选 = 该字辈内 高标绕异动接力（近20日有涨停+近3日|涨跌|<5%+当日09:41涨幅>1%）
            或 竞价弹簧（近2日竞价触跌停未封死+当日09:41涨幅>0）；
  4) 空仓日主链无卡时全仓买，T+1 09:30–09:40:59 卖。
"""
import json
import statistics as ST
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402
import auction_spring_20261203 as AS  # noqa: E402

END = "2026-12-03"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def tags_of(name):
    n = (name or "").replace(" ", "")
    for w in ("股份", "集团", "科技", "有限", "公司", "ST", "*", "退"):
        n = n.replace(w, "")
    tags = set()
    for ch in n:
        if "一" <= ch <= "鿿":
            tags.add(ch)          # 单字（阳/洋/东/海/龙/马/天/华/金/中…）
    if any(x in n for x in ("阳", "洋", "杨", "羊", "扬")):
        tags.add("YANG")          # 同音字辈：阳/洋/杨/羊/扬
    if "东方" in n:
        tags.add("东方")           # 东方系（东方海洋/东方新能/东方日升/大东方…）
    return tags


def bear_old(d, e):
    bars = R.mn(d).get(R.sym(e["code"])) or {}
    up = dn = 0.0
    for hm, b in bars.items():
        if hm > e["t"][:5]:
            continue
        o, cl = float(b["open"]), float(b["close"])
        amt = float(b.get("amount") or 0)
        if cl >= o:
            up += amt
        else:
            dn += amt
    return dn / (up + dn) if (up + dn) > 0 else 0.0


def main():
    X.END = END
    X.FIXED_SELL_END = "09:40"
    R.ALL_DAY_NEW = True
    R.NEW_END = "14:56:59"
    ds = R.days(X.START, END)
    grouped = {}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        grouped.setdefault(e["D"], []).append(e)
    R._EVENTS.update(grouped)
    R.prepare(ds, END)
    tags5 = {d: set().union(*[R.tags(d, x) for x in FIVE]) for d in ds}
    theme = {}
    for d in ds:
        p = ROOT / "results/_live" / d / "card_log.jsonl"
        if p.exists():
            for l in p.open(encoding="utf-8", errors="replace"):
                try:
                    e = json.loads(l)
                except ValueError:
                    continue
                theme[(d, str(e.get("code")), str(e.get("t")))] = e.get("theme_n") or 0
    DEC = {}
    for d in ds:
        ev = X.bucketed(d, 1)
        pick = None
        for a, b in X.session_buckets(1):
            if a < "09:41" or a >= "15:00":
                continue
            xs = [e for e in ev[a] if e["new"] == 0
                  and (e["code"] in tags5[d] or (theme.get((d, e["code"], e["t"])) or 0) >= 3)
                  and bear_old(d, e) <= 0.50]
            for e in xs:
                f, why = R.next_fill(d, e)
                if f:
                    pick = {"code": e["code"], "buy": f["buy_px"], "name": e["name"]}
                    break
            if pick:
                break
        DEC[d] = pick
    days = RP.day_dirs("2026-09-01", END)
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    names = {}
    for l in (RP.MKT / END / "security_master.jsonl").open(encoding="utf-8"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("code") and r.get("name"):
            names[str(r["code"])] = r["name"]
    tag_map = {c: tags_of(n) for c, n in names.items()}

    def strongest_cohort(D):
        i = days.index(D)
        recent = days[max(0, i - 3):i]
        zt = defaultdict(int)
        rets = defaultdict(list)
        for c, series in hist.items():
            tg = tag_map.get(c) or set()
            if not tg:
                continue
            rr = [r for d0, r in series if d0 in recent]
            if len(rr) < 2:
                continue
            pct = (float(rr[-1]["close"]) / float(rr[0]["preClose"]) - 1) * 100
            z = 0
            for r in rr:
                lu = float(r.get("limitUp") or 0)
                if lu > 0 and float(r.get("close") or 0) >= lu - 0.005:
                    z += 1
            for t in tg:
                zt[t] += z
                rets[t].append(pct)
        best = None
        for t, z in zt.items():
            if z >= 2 and len(rets[t]) >= 3:
                m = ST.fmean(rets[t])
                key = (z, m)   # 先比涨停家数（广度），再比平均涨幅
                if best is None or key > best[0]:
                    best = (key, t, z, m)
        return (best[1], best[2], best[3]) if best else None

    def dip_pick(D):
        """超跌D：60日跌30%+昨日缩量止跌+早盘净流入>0+09:41涨幅[-2,+3]。"""
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        best, best_amt = None, -1.0
        for c, bars in mn.items():
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            series = [(d0, r) for d0, r in hist.get(c, []) if d0 < D]
            if len(series) < 25:
                continue
            last = series[-1][1]
            pc = float((kd.get(c) or {}).get("preClose") or 0)
            if pc <= 0:
                continue
            try:
                base = series[-60][1] if len(series) >= 60 else series[0][1]
                drop = (float(last["close"]) / float(base["close"]) - 1) * 100
                if drop > -30:
                    continue
                chg = (float(last["close"]) / float(last["preClose"]) - 1) * 100
                if abs(chg) >= 4:
                    continue
                ld = float(last.get("limitDown") or 0)
                if ld > 0 and float(last["close"]) <= ld + 0.005:
                    continue
                vols = [float(r.get("volume") or 0) for _, r in series[-21:-1] if float(r.get("volume") or 0) > 0]
                if vols and float(last.get("volume") or 0) > ST.fmean(vols):
                    continue
                up = dn = 0.0
                for hm, b in bars.items():
                    if hm > "09:41":
                        continue
                    o2, c2 = float(b["open"]), float(b["close"])
                    amt2 = float(b.get("amount") or 0)
                    if c2 >= o2:
                        up += amt2
                    else:
                        dn += amt2
                if up - dn <= 0:
                    continue
            except (TypeError, ValueError, KeyError):
                continue
            for hm in sorted(bars):
                if not ("09:41" <= hm <= "10:00"):
                    continue
                pct = (float(bars[hm]["close"]) / pc - 1) * 100
                if -2.0 <= pct <= 3.0:
                    amt = float(bars[hm].get("amount") or 0)
                    if amt > best_amt:
                        best_amt = amt
                        best = (amt, c, float(bars[hm]["open"]), hm, pct)
                    break
        return best

    def fill(D):
        sc = strongest_cohort(D)
        tag, zt_c, m_c = sc if sc else (None, 0, 0.0)
        members = [c for c, tg in tag_map.items() if tag and tag in tg]
        # 路由：玄学季(10-11月) 且 字辈强(近3日涨停≥2家、平均涨幅>1.5%) → 字辈优先；否则超跌D
        strong = bool(sc) and zt_c >= 2 and m_c > 1.5 and D[5:7] in ("10", "11")
        if not strong:
            dip = dip_pick(D)
            if dip:
                kind = "超跌+字辈" if (sc and dip[1] in members) else "超跌"
                return (kind, tag or "-", dip)
            return None
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        # a) 高标绕异动接力
        best_a = None
        for c in members:
            series = [(d0, r) for d0, r in hist.get(c, []) if d0 < D]
            if len(series) < 22:
                continue
            last3 = series[-3:]
            if any(abs((float(r["close"]) / float(r["preClose"]) - 1) * 100) >= 5 for _, r in last3):
                continue
            had_lu = False
            for _, r in series[-20:]:
                lu = float(r.get("limitUp") or 0)
                if lu > 0 and float(r.get("close") or 0) >= lu - 0.005:
                    had_lu = True
                    break
            if not had_lu:
                continue
            pc = float((kd.get(c) or {}).get("preClose") or 0)
            bars = mn.get(c) or {}
            for hm in sorted(bars):
                if not ("09:41" <= hm <= "10:00"):
                    continue
                pct = (float(bars[hm]["close"]) / pc - 1) * 100 if pc > 0 else 0
                if pct > 1.0:
                    amt = float(bars[hm].get("amount") or 0)
                    if best_a is None or amt > best_a[0]:
                        best_a = (amt, c, float(bars[hm]["open"]), hm, pct)
                    break
        # b) 竞价弹簧（字辈内低位补涨，开盘非跌停即可买）
        i = days.index(D)
        touched = set()
        for pd in days[max(0, i - 2):i]:
            touched |= AS.auction_touch(pd)
        best_b = None
        for c in members:
            if c not in touched:
                continue
            r = kd.get(c) or {}
            ld = float(r.get("limitDown") or 0)
            op = float(r.get("open") or 0)
            if ld > 0 and op <= ld + 0.005:
                continue
            pc = float(r.get("preClose") or 0)
            bars = mn.get(c) or {}
            for hm in sorted(bars):
                if not ("09:41" <= hm <= "10:00"):
                    continue
                pct = (float(bars[hm]["close"]) / pc - 1) * 100 if pc > 0 else 0
                amt = float(bars[hm].get("amount") or 0)
                if best_b is None or amt > best_b[0]:
                    best_b = (amt, c, float(bars[hm]["open"]), hm, pct)
                break
        if best_b:
            return ("竞价弹簧", tag, best_b)
        if best_a:
            return ("高标接力", tag, best_a)
        return None

    def run(mode):
        cash, pos, rows_, empty = 100000.0, None, [], 0
        for D in ds:
            if pos:
                ex = RP.exit_with(RP.load_minute(D), pos["code"], pos["buy"])
                if ex:
                    ret = (ex["sell"] * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
                    cash += pos["qty"] * ex["sell"] * (1 - R.FEE)
                    rows_.append({**pos, "ret": ret, "why": ex["why"]})
                    pos = None
            bought = False
            if DEC.get(D):
                d0 = DEC[D]
                qty = int(cash / (d0["buy"] * 100)) * 100
                if qty >= 100:
                    cash -= qty * d0["buy"] * (1 + R.FEE)
                    pos = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty, "D": D}
                    bought = True
            elif mode:
                fp = fill(D)
                if fp:
                    kind, tag, (amt, c, b, hm, pct) = fp
                    qty = int(cash / (b * 100)) * 100
                    if qty >= 100:
                        cash -= qty * b * (1 + R.FEE)
                        pos = {"kind": "fill", "code": c, "buy": b, "qty": qty, "D": D,
                               "how": kind, "cohort": tag, "hm": hm}
                        bought = True
            if not bought:
                empty += 1
            print(f"    {D} cash={cash:.0f} pos={pos and pos['code']}", flush=True)
        if pos:
            close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
            if close > 0:
                cash += pos["qty"] * close
        rets = [r["ret"] for r in rows_]
        fr = [r for r in rows_ if r["kind"] == "fill"]
        st = {"mult": round(cash / 100000, 3), "n": len(rets),
              "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1) if rets else None,
              "avg": round(ST.fmean(rets), 2) if rets else None,
              "daily": round(((cash / 100000) ** (1 / len(ds)) - 1) * 100, 2),
              "worst": round(min(rets), 1) if rets else None, "empty": empty,
              "fill_n": len(fr), "fill_avg": round(ST.fmean([r["ret"] for r in fr]), 2) if fr else None,
              "fill_win": round(sum(1 for r in fr if r["ret"] > 0) / len(fr) * 100, 1) if fr else None}
        for r in fr:
            print(f"   补 {r['D']} {r['code']} {r.get('how')}[{r.get('cohort')}] {r.get('hm')} buy{r['buy']:.2f} ret{r['ret']:+.1f}%", flush=True)
        return st

    print("V3        ", json.dumps(run(None), ensure_ascii=False), flush=True)
    print("V3+名字辈  ", json.dumps(run("cohort"), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
