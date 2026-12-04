# -*- coding: utf-8 -*-
"""tail_fill_variants_20261203.py — 空仓日尾盘全仓补位（零 token；用户令：拒绝1/3仓，只有全仓）。

主链 = V3（G2+阴量≤50%）。仅当当天主链全天无过闸买入卡才补位，且全仓。
变体（控制变量）：
  A  14:31 买：市况 14:30 as-of 的沉淀候选（威科夫/蜡烛/题材）+ 全天阴量≤50%；
  B  14:57 竞价买：同 A 的候选，买入价=当日收盘（集合竞价成交价）；
  C  14:31 买"全天强势"简化候选：14:30 涨幅∈[2%,7%]、价≥全天VWAP、全天阴量≤45%、成交额>2亿，按成交额选第1。
卖出统一 X.sell_plan（T+1 09:30–09:40:59）。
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
import multi_round_20261203 as MR  # noqa: E402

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


def day_bear(mn, c, upto="14:30"):
    up = dn = 0.0
    for hm, b in (mn.get(c) or {}).items():
        if hm > upto:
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
    hist = MR.load_hist()
    REG = {}
    prev_d = None
    for D in ds:
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        lvl = MR.lvl_v2(MR.raw_feats(D, kd, mn, upto="14:30"), MR.max_board(hist, D))
        hot = RP.hot_theme_codes(prev_d) if prev_d else set()
        bestA = bestC = None
        for c in mn:
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            bars = mn.get(c) or {}
            b30 = bars.get("14:30")
            b31 = bars.get("14:31")
            pc = float((kd.get(c) or {}).get("preClose") or 0)
            if not b31 or pc <= 0:
                continue
            # A/B 沉淀候选
            f = RP.feats(hist.get(c, []), D)
            if f:
                f["hot"] = c in hot
                if MR.ok_base(f, lvl) and day_bear(mn, c) <= 0.50:
                    sc = MR.score(f)
                    if bestA is None or sc > bestA[0]:
                        bestA = (sc, c)
            # C 全天强势
            if b30:
                amt = sum(float(b.get("amount") or 0) for hh, b in bars.items() if hh <= "14:30")
                vol = sum(float(b.get("volume") or 0) for hh, b in bars.items() if hh <= "14:30")
                pct = (float(b30["close"]) / pc - 1) * 100
                vwap = (bars.get("14:30") or {}).get("avgPrice")
                strong = (2.0 <= pct <= 7.0 and amt > 2e8 and day_bear(mn, c) <= 0.45
                          and vol > 0 and float(b30["close"]) >= (amt / vol if vol else 0) * 0.995)
                if strong and (bestC is None or amt > bestC[0]):
                    bestC = (amt, c)
        REG[D] = {"A": None, "B": None, "C": None, "lvl": lvl}
        if bestA:
            c = bestA[1]
            REG[D]["A"] = {"code": c, "buy": float(mn[c]["14:31"]["open"])}
            REG[D]["B"] = {"code": c, "buy": float((kd.get(c) or {}).get("close") or mn[c]["14:31"]["open"])}
        if bestC:
            c = bestC[1]
            REG[D]["C"] = {"code": c, "buy": float(mn[c]["14:31"]["open"])}
        prev_d = D

    def run(key):
        cash, pos, rows, empty = 100000.0, None, [], 0
        for D in ds:
            if pos:
                sp = X.sell_plan(D, {"code": pos["code"], "buy_px": pos["buy"], "sell_end": "09:40"})
                ret = (sp["sell_px"] * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
                cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
                rows.append({**pos, "ret": ret})
                pos = None
            bought = False
            if DEC.get(D):
                d0 = DEC[D]
                qty = int(cash / (d0["buy"] * 100)) * 100
                if qty >= 100:
                    cash -= qty * d0["buy"] * (1 + R.FEE)
                    pos = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty, "D": D}
                    bought = True
            elif key and REG[D].get(key):
                rp = REG[D][key]
                qty = int(cash / (rp["buy"] * 100)) * 100
                if qty >= 100:
                    cash -= qty * rp["buy"] * (1 + R.FEE)
                    pos = {"kind": "fill", "code": rp["code"], "buy": rp["buy"], "qty": qty, "D": D}
                    bought = True
            if not bought:
                empty += 1
        if pos:
            close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
            if close > 0:
                cash += pos["qty"] * close
        rets = [r["ret"] for r in rows]
        fr = [r for r in rows if r["kind"] == "fill"]
        st = {"mult": round(cash / 100000, 3), "n": len(rets),
              "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1) if rets else None,
              "avg": round(ST.fmean(rets), 2) if rets else None,
              "daily": round(((cash / 100000) ** (1 / len(ds)) - 1) * 100, 2),
              "worst": round(min(rets), 1) if rets else None, "empty": empty,
              "fill_n": len(fr), "fill_avg": round(ST.fmean([r["ret"] for r in fr]), 2) if fr else None,
              "fill_win": round(sum(1 for r in fr if r["ret"] > 0) / len(fr) * 100, 1) if fr else None}
        print(key or "V3无补位", json.dumps(st, ensure_ascii=False), flush=True)
        for r in fr:
            print(f"   补 {r['D']} {r['code']} buy{r['buy']:.2f} ret{r['ret']:+.1f}%", flush=True)
        return st

    out = {k: run(k) for k in (None, "A", "B", "C")}
    (ROOT / "results/live/tail_fill_variants_20261203.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("WROTE results/live/tail_fill_variants_20261203.json", flush=True)


if __name__ == "__main__":
    main()
