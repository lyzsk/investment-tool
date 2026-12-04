# -*- coding: utf-8 -*-
"""selection_theory_gate_20261203.py — 把沉淀转成可计算信号并回测（零 token）。

特征（全部用 D 之前已收盘的日线，无未来函数）：
  股性 char : lu60 = 近60日涨停次数; zb60 = 近60日炸板次数; amp20 = 近20日振幅中位
  威科夫位置: spring = 昨日刺破20日箱底后收回; joc = 昨日放量收上20日箱顶; pos = 昨收在20日箱体的位置
  蜡烛触发 : hammer 锤子 / engulf 看涨吞没 / star 启明星（昨日起最后1~3根）
闸（在 V2 导师闸 / G2 题材闸之上叠加，任一扩展角度放行）：
  C1 股性:   base OR lu60>=2
  C2 威科夫: base OR spring OR joc
  C3 蜡烛:   base OR hammer OR engulf OR star
  C4 位置+触发(结合): base OR ((spring OR joc OR pos<=0.25) AND (hammer OR engulf OR star))
  G4 新规则可见: base OR (new 且当日 Picker 可见)  —— 对应"新规则登记 POOL_SIGS"后的可达集
买卖同 V2：09:41档第1张/顺延全天、T+1 09:30–09:40:59(-6%/+8%回落2%)、全仓复利。
"""
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import pool_picker_audit as PPA  # noqa: E402

END = "2026-12-03"
MKT = ROOT / "downloads" / "market"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")
TAGS = {}
THEME = {}
VIS = {}


def theme_map(d):
    out = {}
    p = ROOT / "results/_live" / d / "card_log.jsonl"
    if not p.exists():
        return out
    for l in p.open(encoding="utf-8", errors="replace"):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        out[(str(e.get("code")), str(e.get("t")))] = e.get("theme_n") or 0
    return out


def build_series(wanted):
    series = {}
    for d in sorted(p.name for p in MKT.glob("20??-??-??") if (p / "kline_day.jsonl").exists() and p.name <= END):
        for l in (MKT / d / "kline_day.jsonl").open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            c = str(r.get("symbol") or "")[2:]
            if c in wanted:
                series.setdefault(c, []).append((d, r))
    return series


def feats(series, D, c):
    rows = [r for (d, r) in series.get(c, []) if d < D][-60:]
    if len(rows) < 22:
        return None
    last = rows[-1]
    try:
        lo = float(last.get("low"))
        hi = float(last.get("high"))
        cl = float(last.get("close"))
        op = float(last.get("open"))
        vol = float(last.get("volume") or 0)
    except (TypeError, ValueError):
        return None
    lu = sum(1 for r in rows if float(r.get("limitUp") or 0) > 0 and float(r.get("close") or 0) >= float(r["limitUp"]) - 0.005)
    zb = sum(1 for r in rows if float(r.get("limitUp") or 0) > 0 and float(r.get("high") or 0) >= float(r["limitUp"]) - 0.005 and float(r.get("close") or 0) < float(r["limitUp"]) - 0.005)
    amp = ST.median([(float(r["high"]) - float(r["low"])) / float(r["preClose"]) for r in rows[-20:] if float(r.get("preClose") or 0) > 0] or [0.03])
    prior = rows[-21:-1]
    box_hi = max(float(r["high"]) for r in prior)
    box_lo = min(float(r["low"]) for r in prior)
    pos = (cl - box_lo) / (box_hi - box_lo) if box_hi > box_lo else 0.5
    vols = sorted(float(r.get("volume") or 0) for r in rows[:-1]) or [0]
    v85 = vols[int(len(vols) * 0.85)] if vols else 0
    spring = lo < box_lo and cl > box_lo
    joc = cl > box_hi and vol >= v85 > 0
    rng = hi - lo or 1e-9
    body = abs(cl - op)
    lower = min(op, cl) - lo
    upper = hi - max(op, cl)
    hammer = lower >= 2 * body and upper <= body and cl >= lo + rng * 0.66
    engulf = False
    star = False
    if len(rows) >= 2:
        p = rows[-2]
        po, pc = float(p["open"]), float(p["close"])
        engulf = pc < po and cl > op and cl >= po and op <= pc
    if len(rows) >= 3:
        a, b = rows[-3], rows[-2]
        ao, ac, bo, bc = float(a["open"]), float(a["close"]), float(b["open"]), float(b["close"])
        star = ac < ao and abs(bc - bo) < abs(ac - ao) * 0.5 and cl > op and cl >= (ao + ac) / 2
    return {"lu60": lu, "zb60": zb, "amp20": amp, "pos": pos, "spring": spring,
            "joc": joc, "hammer": hammer, "engulf": engulf, "star": star}


def sim_fill(ds, gate, fb):
    """主闸没有买入卡的日子，用 fb(d,e) 在当日 09:41 后补第一张（空仓日补位）。"""
    cash, pos, rows, no_sig = 100000.0, None, [], 0
    for i, d in enumerate(ds):
        after = "09:30:00"
        if pos:
            sp = X.sell_plan(d, pos)
            net = (sp["sell_px"] * (1 - R.FEE) / (pos["buy_px"] * (1 + R.FEE)) - 1) * 100
            cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
            rows.append({**pos, "sell_date": d, **sp, "ret_net": net, "equity": cash, "status": "closed"})
            after = sp["available"]
            pos = None
        ev = X.bucketed(d, 1)
        bought = False

        def run_pass(pred, tier):
            nonlocal cash, pos, bought
            for a, b in X.session_buckets(1):
                if a < "09:41" or a >= "15:00":
                    continue
                xs = [e for e in ev[a] if e["available_t"] >= after and pred(d, e)]
                for e in xs:
                    f, why = R.next_fill(d, e)
                    if not f:
                        continue
                    qty = int(cash / (f["buy_px"] * 100)) * 100
                    if qty < 100:
                        continue
                    cash -= qty * f["buy_px"] * (1 + R.FEE)
                    pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"], "new": e["new"],
                           "width": 1, "preferred": "09:41", "nth": 1, "fallback": "15:00",
                           "bucket_start": a, "bucket_end": b, "sell_end": "09:40",
                           "signal_t": e["t"], "available_t": e["available_t"], "signal_px": e["px"],
                           "tier": tier, **f, "qty": qty, "source": e["source"]}
                    bought = True
                    return

        run_pass(gate, "gate")
        if not bought and fb is not None:
            run_pass(fb, "ext")
        if not bought:
            no_sig += 1
    if pos:
        close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
        equity = cash + pos["qty"] * close
        rows.append({**pos, "sell_date": "待卖", "sell_px": close, "sell_t": "-", "why": "持仓中",
                     "ret_net": (close / pos["buy_px"] / (1 + R.FEE) - 1) * 100, "equity": equity, "status": "open"})
    else:
        equity = cash
    cl = [r for r in rows if r["status"] == "closed"]
    rets = [r["ret_net"] for r in cl]
    ext = [r for r in cl if r.get("tier") == "ext"]
    return {"rows": rows, "n": len(rets), "win": sum(x > 0 for x in rets) / len(rets) * 100 if rets else None,
            "avg": ST.fmean(rets) if rets else None, "mult": equity / 100000,
            "daily": ((equity / 100000) ** (1 / len(ds)) - 1) * 100, "no_sig": no_sig,
            "ext_n": len(ext), "ext_avg": ST.fmean([r["ret_net"] for r in ext]) if ext else None,
            "ext_win": (sum(1 for r in ext if r["ret_net"] > 0) / len(ext) * 100) if ext else None,
            "worst": min(rets) if rets else None}


def sim(ds, gate):
    cash, pos, rows, no_sig = 100000.0, None, [], 0
    for i, d in enumerate(ds):
        after = "09:30:00"
        if pos:
            sp = X.sell_plan(d, pos)
            net = (sp["sell_px"] * (1 - R.FEE) / (pos["buy_px"] * (1 + R.FEE)) - 1) * 100
            cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
            rows.append({**pos, "sell_date": d, **sp, "ret_net": net, "equity": cash, "status": "closed"})
            after = sp["available"]
            pos = None
        ev = X.bucketed(d, 1)
        bought = False
        for a, b in X.session_buckets(1):
            if a < "09:41" or a >= "15:00":
                continue
            xs = [e for e in ev[a] if e["available_t"] >= after and gate(d, e)]
            for e in xs:
                f, why = R.next_fill(d, e)
                if not f:
                    continue
                qty = int(cash / (f["buy_px"] * 100)) * 100
                if qty < 100:
                    continue
                cash -= qty * f["buy_px"] * (1 + R.FEE)
                tier = "gate" if (e["code"] in TAGS[d] or (e["new"] == 0 and (THEME.get((d, e["code"], e["t"])) or 0) >= 3)) else "ext"
                pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"], "new": e["new"],
                       "width": 1, "preferred": "09:41", "nth": 1, "fallback": "15:00",
                       "bucket_start": a, "bucket_end": b, "sell_end": "09:40",
                       "signal_t": e["t"], "available_t": e["available_t"], "signal_px": e["px"],
                       "tier": tier, **f, "qty": qty, "source": e["source"]}
                bought = True
                break
            if bought:
                break
        if not bought:
            no_sig += 1
    if pos:
        close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
        equity = cash + pos["qty"] * close
        rows.append({**pos, "sell_date": "待卖", "sell_px": close, "sell_t": "-", "why": "持仓中",
                     "ret_net": (close / pos["buy_px"] / (1 + R.FEE) - 1) * 100, "equity": equity, "status": "open"})
    else:
        equity = cash
    cl = [r for r in rows if r["status"] == "closed"]
    rets = [r["ret_net"] for r in cl]
    ext = [r for r in cl if r.get("tier") == "ext"]
    return {"rows": rows, "n": len(rets), "win": sum(x > 0 for x in rets) / len(rets) * 100 if rets else None,
            "avg": ST.fmean(rets) if rets else None, "mult": equity / 100000,
            "daily": ((equity / 100000) ** (1 / len(ds)) - 1) * 100, "no_sig": no_sig,
            "ext_n": len(ext), "ext_avg": ST.fmean([r["ret_net"] for r in ext]) if ext else None,
            "ext_win": (sum(1 for r in ext if r["ret_net"] > 0) / len(ext) * 100) if ext else None,
            "worst": min(rets) if rets else None}


def main():
    global TAGS, THEME, VIS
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
    TAGS = {d: set().union(*[R.tags(d, x) for x in FIVE]) for d in ds}
    THEME = {(d, c, t): n for d in ds for (c, t), n in theme_map(d).items()}
    wanted = {e["code"] for d in ds for e in R.events(d, END)}
    series = build_series(wanted)
    print("series codes", len(series), flush=True)
    FC = {}

    def F(d, c):
        if (d, c) not in FC:
            FC[(d, c)] = feats(series, d, c)
        return FC[(d, c)]

    for d in ds:
        try:
            pr, _ = PPA.pool_states(d)
            VIS[d] = pr
        except Exception:   # noqa: BLE001
            VIS[d] = None

    def vis(d, e):
        pr = VIS.get(d)
        if not pr:
            return False
        try:
            return bool(PPA.member_at(pr, e["code"], e["available_t"]))
        except Exception:   # noqa: BLE001
            return False

    def base(d, e):
        return e["new"] == 0 and (e["code"] in TAGS[d] or (THEME.get((d, e["code"], e["t"])) or 0) >= 3)

    def g4(d, e):
        return base(d, e) or (e["new"] == 1 and vis(d, e))

    def c1(d, e):
        if base(d, e):
            return True
        f = F(d, e["code"])
        return bool(f and f["lu60"] >= 2)

    def c2(d, e):
        if base(d, e):
            return True
        f = F(d, e["code"])
        return bool(f and (f["spring"] or f["joc"]))

    def c3(d, e):
        if base(d, e):
            return True
        f = F(d, e["code"])
        return bool(f and (f["hammer"] or f["engulf"] or f["star"]))

    def c4(d, e):
        if base(d, e):
            return True
        f = F(d, e["code"])
        return bool(f and (f["spring"] or f["joc"] or f["pos"] <= 0.25) and (f["hammer"] or f["engulf"] or f["star"]))

    def fb0(d, e):
        return e["new"] == 0

    def fb1(d, e):
        return e["new"] == 0 and (THEME.get((d, e["code"], e["t"])) or 0) >= 2

    def fb2(d, e):
        if e["new"] != 0:
            return False
        f = F(d, e["code"])
        return bool(f and (f["hammer"] or f["engulf"] or f["star"]))

    def fb3(d, e):
        return fb1(d, e) or fb2(d, e)

    def fb4(d, e):
        return fb1(d, e) and fb2(d, e)

    out = {}
    for name, g, fb in (("G2题材", base, None), ("G4+新规则可见", g4, None), ("C1+股性", c1, None),
                        ("C2+威科夫", c2, None), ("C3+蜡烛", c3, None), ("C4+位置×触发", c4, None),
                        ("G2+补位任意", base, fb0), ("G2+补位题材≥2", base, fb1),
                        ("G2+补位蜡烛", base, fb2), ("G2+补位题材或蜡烛", base, fb3),
                        ("G2+补位题材且蜡烛", base, fb4)):
        st = sim_fill(ds, g, fb) if fb is not None else sim(ds, g)
        out[name] = {k: v for k, v in st.items() if k != "rows"}
        print(name, json.dumps(out[name], ensure_ascii=False), flush=True)
    (ROOT / "results/live/selection_theory_gate_20261203.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("WROTE results/live/selection_theory_gate_20261203.json", flush=True)


if __name__ == "__main__":
    main()
