# -*- coding: utf-8 -*-
"""auction_spring_20261203.py — "竞价弹簧"信号（零 token）。

来源（用户 12/03 晚指出百洋股份 002696）：10/23、10/26 集合竞价都打到跌停价但收盘未封死，
T91 要求"封死跌停"抓不到。连续两日竞价触跌停=恐慌盘被消化，次日/当日地天板。
规则：近 2 日（D-2/D-1）至少 1 日 call_auction_open 有 price<=limitDown+0.005；
  当日 open > limitDown（非地板开）；09:41–10:00 涨幅>0 第一根分钟 open 买（全仓）；
  T+1 09:30–09:40:59 卖。空仓日主链无卡才启用；另报全期独立表现。
"""
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402

END = "2026-12-03"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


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


def auction_touch(d, codes=None):
    """当日集合竞价触及跌停价的票集合。"""
    out = set()
    p = RP.MKT / d / "call_auction_open.jsonl"
    if not p.exists():
        return out
    kd = RP.load_day(d)
    for l in p.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        c = str(r.get("symbol") or "")[2:]
        if codes and c not in codes:
            continue
        ld = float((kd.get(c) or {}).get("limitDown") or 0)
        if ld > 0 and float(r.get("price") or 0) <= ld + 0.005:
            out.add(c)
    return out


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
    tags = {d: set().union(*[R.tags(d, x) for x in FIVE]) for d in ds}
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
                  and (e["code"] in tags[d] or (theme.get((d, e["code"], e["t"])) or 0) >= 3)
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

    def spring_pick(D):
        i = days.index(D)
        prev2 = days[max(0, i - 2):i]
        touched = set()
        for pd in prev2:
            touched |= auction_touch(pd)
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        best = None
        for c in touched:
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            r = kd.get(c) or {}
            ld = float(r.get("limitDown") or 0)
            op = float(r.get("open") or 0)
            pc = float(r.get("preClose") or 0)
            if pc <= 0 or (ld > 0 and op <= ld + 0.005):
                continue
            bars = mn.get(c) or {}
            for hm in sorted(bars):
                if not ("09:41" <= hm <= "10:00"):
                    continue
                pct = (float(bars[hm]["close"]) / pc - 1) * 100
                if pct > 0:
                    amt = float(bars[hm].get("amount") or 0)
                    if best is None or amt > best[0]:
                        best = (amt, c, float(bars[hm]["open"]), hm, pct)
                    break
        return best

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
                fp = spring_pick(D)
                if fp:
                    amt, c, b, hm, pct = fp
                    qty = int(cash / (b * 100)) * 100
                    if qty >= 100:
                        cash -= qty * b * (1 + R.FEE)
                        pos = {"kind": "fill", "code": c, "buy": b, "qty": qty, "D": D, "hm": hm, "pct": pct}
                        bought = True
            if not bought:
                empty += 1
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
            print(f"   补 {r['D']} {r['code']} {r.get('hm')} buy{r['buy']:.2f} ret{r['ret']:+.1f}% {r.get('why')}", flush=True)
        return st

    print("V3       ", json.dumps(run(None), ensure_ascii=False), flush=True)
    print("V3+竞价弹簧", json.dumps(run("spring"), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
