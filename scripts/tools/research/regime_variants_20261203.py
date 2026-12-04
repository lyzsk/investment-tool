# -*- coding: utf-8 -*-
"""regime_variants_20261203.py — regime(市况+沉淀) 单独 as-of 与主链组合对照（零 token）。

主链 = V3（G2 + 阴量≤50%，已批准）；regime = 市况+威科夫/蜡烛/题材独立候选（09:42 open 买）。
变体（控制变量）：
  R0 主链 V3（无补位）
  R1 regime 单独（每天有候选就买，全仓）
  R2 = V7：主链优先 + regime 空仓补位 1/3
  R3 regime 优先（regime 有候选就用 regime，否则主链卡）
  R4 regime+阴量≤50%（主链不变，regime 候选加资金质量闸）
  R5 regime 只做中性/强（冰点/弱市不做）
  R6 regime 不追高（09:42 涨幅 <8%）
  R7 regime 单独 + 全部过滤(R4+R5+R6)
  R8 主链 + regime 提升版补位 1/3(R4+R5+R6)
卖出统一 X.sell_plan（与 G2 同口径）。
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


def bear(mn, c, upto="09:41"):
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

    def decide():
        out = {}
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
                        pick = {"code": e["code"], "buy": f["buy_px"]}
                        break
                if pick:
                    break
            out[d] = pick
        return out

    DEC = decide()
    hist = MR.load_hist()
    REG = {}
    prev_d = None
    for D in ds:
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        lvl = MR.lvl_v2(MR.raw_feats(D, kd, mn), MR.max_board(hist, D))
        hot = RP.hot_theme_codes(prev_d) if prev_d else set()
        best = None
        for c in mn:
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            f = RP.feats(hist.get(c, []), D)
            if not f:
                continue
            f["hot"] = c in hot
            if not MR.ok_base(f, lvl):
                continue
            sc = MR.score(f)
            if best is None or sc > best[0]:
                best = (sc, c)
        REG[D] = {"level": lvl, "pick": None}
        if best:
            c = best[1]
            ent = next((mn[c][hh] for hh in sorted(mn[c]) if hh >= "09:42"), None)
            if ent is not None:
                pc = float((kd.get(c) or {}).get("preClose") or 0)
                b = float(ent["open"])
                REG[D]["pick"] = {"code": c, "buy": b, "bear": bear(mn, c),
                                  "pct": (b / pc - 1) * 100 if pc > 0 else 0.0}
        prev_d = D

    def run(mode, filt=None, frac=1 / 3):
        cash, pos, rows, empty = 100000.0, None, [], 0
        for D in ds:
            if pos:
                sp = X.sell_plan(D, {"code": pos["code"], "buy_px": pos["buy"], "sell_end": "09:40"})
                ret = (sp["sell_px"] * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
                cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
                rows.append({**pos, "ret": ret, "sell_date": D})
                pos = None
            rp = REG[D]["pick"]
            if rp and filt and not filt(REG[D]["level"], rp):
                rp = None
            bought = False
            if mode == "regime_only":
                if rp:
                    qty = int(cash / (rp["buy"] * 100)) * 100
                    if qty >= 100:
                        cash -= qty * rp["buy"] * (1 + R.FEE)
                        pos = {"kind": "regime", "code": rp["code"], "buy": rp["buy"], "qty": qty, "D": D}
                        bought = True
            elif mode == "regime_first":
                if rp:
                    qty = int(cash / (rp["buy"] * 100)) * 100
                    if qty >= 100:
                        cash -= qty * rp["buy"] * (1 + R.FEE)
                        pos = {"kind": "regime", "code": rp["code"], "buy": rp["buy"], "qty": qty, "D": D}
                        bought = True
                if not bought and DEC.get(D):
                    d0 = DEC[D]
                    qty = int(cash / (d0["buy"] * 100)) * 100
                    if qty >= 100:
                        cash -= qty * d0["buy"] * (1 + R.FEE)
                        pos = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty, "D": D}
                        bought = True
            else:   # main_first + 空仓补位 frac
                if DEC.get(D):
                    d0 = DEC[D]
                    qty = int(cash / (d0["buy"] * 100)) * 100
                    if qty >= 100:
                        cash -= qty * d0["buy"] * (1 + R.FEE)
                        pos = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty, "D": D}
                        bought = True
                elif rp and frac > 0:
                    qty = int(cash * frac / (rp["buy"] * 100)) * 100
                    if qty >= 100:
                        cash -= qty * rp["buy"] * (1 + R.FEE)
                        pos = {"kind": "regime", "code": rp["code"], "buy": rp["buy"], "qty": qty, "D": D}
                        bought = True
            if not bought:
                empty += 1
        if pos:
            close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
            if close > 0:
                cash += pos["qty"] * close
        return cash / 100000, rows, empty

    def report(name, mult, rows, empty):
        rets = [r["ret"] for r in rows]
        rg = [r["ret"] for r in rows if r["kind"] == "regime"]
        mn_ = [r["ret"] for r in rows if r["kind"] == "main"]
        st = {"mult": round(mult, 3), "n": len(rets),
              "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1) if rets else None,
              "avg": round(ST.fmean(rets), 2) if rets else None,
              "daily": round((mult ** (1 / len(ds)) - 1) * 100, 2),
              "worst": round(min(rets), 1) if rets else None, "empty": empty,
              "regime_n": len(rg), "regime_win": round(sum(v > 0 for v in rg) / len(rg) * 100, 1) if rg else None,
              "regime_avg": round(ST.fmean(rg), 2) if rg else None,
              "main_n": len(mn_), "main_win": round(sum(v > 0 for v in mn_) / len(mn_) * 100, 1) if mn_ else None}
        print(name, json.dumps(st, ensure_ascii=False), flush=True)
        return st

    out = {}
    m, r_, e_ = run("main_first", frac=0)
    out["R0_主链V3"] = report("R0_主链V3", m, r_, e_)
    m, r_, e_ = run("regime_only")
    out["R1_regime单独"] = report("R1_regime单独", m, r_, e_)
    m, r_, e_ = run("main_first", frac=1 / 3)
    out["R2_V7补位"] = report("R2_V7补位", m, r_, e_)
    m, r_, e_ = run("regime_first")
    out["R3_regime优先"] = report("R3_regime优先", m, r_, e_)
    f_bear = lambda lvl, rp: rp["bear"] <= 0.50
    f_lvl = lambda lvl, rp: lvl in ("中性", "强")
    f_pct = lambda lvl, rp: rp["pct"] < 8.0
    f_all = lambda lvl, rp: f_bear(lvl, rp) and f_lvl(lvl, rp) and f_pct(lvl, rp)
    for name, filt, mode in (("R4_主链+阴量regime", f_bear, "main_first"),
                             ("R5_主链+只做中性强", f_lvl, "main_first"),
                             ("R6_主链+不追高", f_pct, "main_first"),
                             ("R7_regime单独全过滤", f_all, "regime_only"),
                             ("R8_主链+全过滤补位", f_all, "main_first")):
        m, r_, e_ = run(mode, filt=filt, frac=1 / 3)
        out[name] = report(name, m, r_, e_)
    (ROOT / "results/live/regime_variants_20261203.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("WROTE results/live/regime_variants_20261203.json", flush=True)


if __name__ == "__main__":
    main()
