# -*- coding: utf-8 -*-
"""kline_sim_gate_20261203.py — K线相似度接主链（零 token）。

对 V3 主链每天的买入票：取当日 09:30–09:41 的 12 根分钟 close 作为目标路径，
在该票过去 20 个交易日的同一时段路径里找 top3 最相似日（kline_similarity.match），
特征 sim_edge = 这 3 天的"当日09:41买 → 次日09:40卖"收益中位数。
变体（控制变量）：V3 原样 vs V3+sim_edge>0（被拦则当天空仓，不做顺延替代=保守估计）。
卖出统一 X.sell_plan（与 G2 同口径）。
"""
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/engine/decide"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402
import kline_similarity as KS  # noqa: E402

END = "2026-12-03"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")
HMS = [f"09:{m:02d}" for m in range(30, 42)]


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


def path_of(mn, c):
    bars = mn.get(c) or {}
    return [float(bars[hm]["close"]) for hm in HMS if hm in bars]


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
    all_days = RP.day_dirs("2026-09-01", END)

    def sim_edge(D, c):
        idx = all_days.index(D)
        prev20 = all_days[max(0, idx - 20):idx]
        tgt = path_of(RP.load_minute(D), c)
        if len(tgt) < 8:
            return None, []
        cands, rets = {}, {}
        for pd in prev20:
            pth = path_of(RP.load_minute(pd), c)
            if len(pth) < 8:
                continue
            cands[pd] = pth
            ni = all_days.index(pd) + 1
            if ni < len(all_days):
                nb = RP.load_minute(all_days[ni]).get(c) or {}
                b40 = nb.get("09:40")
                if b40:
                    rets[pd] = (float(b40["close"]) / pth[-1] - 1) * 100
        if len(cands) < 3:
            return None, []
        hits = KS.match(tgt, list(cands.items()), k=3, n=len(tgt))
        det = [(key, round(dist, 3), rets.get(key)) for key, dist in hits]
        vals = [r for _, _, r in det if r is not None]
        return (ST.median(vals) if vals else None), det

    edges = {}
    for D, pick in DEC.items():
        if not pick:
            continue
        e_, det = sim_edge(D, pick["code"])
        edges[D] = e_
        print(f"{D} {pick['name']}({pick['code']}) sim_edge={None if e_ is None else round(e_, 2)} top3={det}", flush=True)

    def run(use_sim):
        cash, pos, rows, empty = 100000.0, None, [], 0
        for D in ds:
            if pos:
                sp = X.sell_plan(D, {"code": pos["code"], "buy_px": pos["buy"], "sell_end": "09:40"})
                ret = (sp["sell_px"] * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
                cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
                rows.append({**pos, "ret": ret})
                pos = None
            bought = False
            d0 = DEC.get(D)
            if d0 and (not use_sim or (edges.get(D) is not None and edges[D] > 0)):
                qty = int(cash / (d0["buy"] * 100)) * 100
                if qty >= 100:
                    cash -= qty * d0["buy"] * (1 + R.FEE)
                    pos = {"code": d0["code"], "buy": d0["buy"], "qty": qty, "D": D}
                    bought = True
            if not bought:
                empty += 1
        if pos:
            close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
            if close > 0:
                cash += pos["qty"] * close
        rets = [r["ret"] for r in rows]
        return {"mult": round(cash / 100000, 3), "n": len(rets),
                "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1) if rets else None,
                "avg": round(ST.fmean(rets), 2) if rets else None,
                "daily": round(((cash / 100000) ** (1 / len(ds)) - 1) * 100, 2),
                "worst": round(min(rets), 1) if rets else None, "empty": empty}

    print("V3       ", json.dumps(run(False), ensure_ascii=False), flush=True)
    print("V3+sim>0 ", json.dumps(run(True), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
