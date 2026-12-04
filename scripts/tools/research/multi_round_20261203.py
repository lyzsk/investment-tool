# -*- coding: utf-8 -*-
"""multi_round_20261203.py — 多轮对照（零 token）：
R1 主仓题材阈值：G2 的 theme_n>=3 vs >=2 vs >=1（都是 导师 OR 题材）。
R2 市况分档：v2（旧阈值）vs v3（收紧高潮/冰点/退潮）。
R3 补位档：base（位置+触发双沉淀）vs single（单沉淀降级）。
R4 补位仓位：1/5、1/3、1/2。
输出：各组合 倍数/总笔/总胜率/主仓/补位/空仓日数。
卖出统一：T+1 09:30–09:40:59，-6%/+8%回落2%/截止。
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
import regime_fill_probe_20261203 as RP  # noqa: E402

END = "2026-12-03"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def load_hist():
    hist = {}
    for d in RP.day_dirs("2026-09-01", END):
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    return hist


def max_board(hist, D):
    mb = 0
    for series in hist.values():
        cnt = 0
        for r in reversed([r for (d, r) in series if d < D][-10:]):
            lu = float(r.get("limitUp") or 0)
            if lu > 0 and float(r.get("close") or 0) >= lu - 0.005:
                cnt += 1
            else:
                break
        mb = max(mb, cnt)
    return mb


def raw_feats(D, kd, mn, upto="09:41"):
    pre = f"{int(upto[:2]):02d}:{max(0, int(upto[3:]) - 5):02d}"
    p = RP.MKT / D / "index_snap.jsonl"
    last41, last36 = {}, {}
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            s, t = str(r.get("s")), str(r.get("t") or "")
            if s in ("sh000001", "sz399006", "sz399303") and t[:5] <= upto:
                last41[s] = (float(r.get("p") or 0), float(r.get("pc") or 0))
                if t[:5] <= pre:
                    last36[s] = float(r.get("p") or 0)
    idxp = [(v[0] / v[1] - 1) * 100 for v in last41.values() if v[0] > 0 and v[1] > 0]
    idx = ST.fmean(idxp) if idxp else 0.0
    sl = [(last41[s][0] / last36[s] - 1) * 100 for s in last41 if s in last36 and last36[s] > 0]
    slope = ST.fmean(sl) if sl else 0.0
    up = dn = zt = touched = 0
    for c, bars in mn.items():
        r = kd.get(c)
        if not r:
            continue
        try:
            pc = float(r.get("preClose") or 0)
            lu = float(r.get("limitUp") or 0)
        except (TypeError, ValueError):
            continue
        if pc <= 0:
            continue
        cls = [float(b["close"]) for hh, b in bars.items() if hh <= upto]
        his = [float(b["high"]) for hh, b in bars.items() if hh <= upto]
        if not cls:
            continue
        px = cls[-1]
        up += px > pc
        dn += px < pc
        if lu > 0:
            zt += px >= lu - 0.005
            touched += max(his or [0]) >= lu - 0.005
    return {"idx": idx, "slope": slope, "br": up / max(1, up + dn),
            "zt": zt, "seal": zt / max(1, touched)}


def lvl_v2(f, mb):
    if mb >= 5 and f["zt"] >= 12 and f["seal"] >= 0.7:
        return "高潮"
    if mb <= 3 and f["zt"] <= 15 and f["br"] < 0.45:
        return "冰点"
    if f["slope"] <= -0.3 and f["br"] < 0.5:
        return "退潮"
    if f["idx"] >= 0.25 and f["br"] >= 0.55 and f["slope"] >= -0.1:
        return "强"
    return "中性"


def lvl_v3(f, mb):
    if f["zt"] >= 20 and mb >= 5 and f["seal"] >= 0.8:
        return "高潮"
    if f["zt"] <= 12 and f["br"] < 0.4:
        return "冰点"
    if f["slope"] <= -0.35 and f["br"] < 0.45:
        return "退潮"
    if f["idx"] >= 0.3 and f["br"] >= 0.55 and f["slope"] >= 0:
        return "强"
    return "中性"


def ok_base(f, lvl):
    if lvl in ("退潮", "高潮"):
        return False
    if lvl == "冰点":
        return f["spring"] or (f["hammer"] and f["pos"] <= 0.3)
    if lvl == "强":
        return f["joc"] and f["hot"]
    return f["joc"] or ((f["engulf"] or f["star"]) and f["hot"])


def ok_single(f, lvl):
    if lvl in ("退潮", "高潮"):
        return False
    if lvl == "冰点":
        return f["spring"] or f["hammer"] or f["engulf"] or f["star"]
    if lvl == "强":
        return f["joc"] or (f["star"] and f["hot"])
    return f["joc"] or f["engulf"] or f["star"] or (f["hammer"] and (f["hot"] or f["pos"] <= 0.3))


def score(f):
    return (2 * f["spring"] + 2 * f["joc"] + f["hammer"] + f["engulf"] + f["star"]
            + f["hot"] + (f["lu60"] >= 2))


def main():
    X.END = END
    X.FIXED_SELL_END = "09:40"
    R.ALL_DAY_NEW = True
    R.NEW_END = "14:56:59"
    ds = R.days("2026-10-26", END)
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
    hist = load_hist()

    def decide(k):
        out = {}
        for d in ds:
            ev = X.bucketed(d, 1)
            pick = None
            for a, b in X.session_buckets(1):
                if a < "09:41" or a >= "15:00":
                    continue
                xs = [e for e in ev[a] if e["new"] == 0 and
                      (e["code"] in tags[d] or (theme.get((d, e["code"], e["t"])) or 0) >= k)]
                for e in xs:
                    f, why = R.next_fill(d, e)
                    if f:
                        pick = {"code": e["code"], "buy": f["buy_px"]}
                        break
                if pick:
                    break
            out[d] = pick
        return out

    DEC = {k: decide(k) for k in (3, 2, 1)}
    # 状态：主仓 M3/M2/M1（无补位）；G2 主仓 + 补位(市况 v2/v3 × base/single × 仓位)
    states = {}
    for k in (3, 2, 1):
        states[("M", k)] = {"cash": 100000.0, "pos": None, "rows": [], "empty": 0, "main": DEC[k], "fill": None, "frac": 0}
    for rv in ("v2", "v3"):
        for tier in ("base", "single"):
            for frac in (0.2, 1 / 3, 0.5):
                states[("F", rv, tier, frac)] = {"cash": 100000.0, "pos": None, "rows": [], "empty": 0,
                                                 "main": DEC[3], "fill": (rv, tier), "frac": frac}
    prev_d = None
    lvls = {d: {} for d in ds}
    for D in ds:
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        mb = max_board(hist, D)
        rf = raw_feats(D, kd, mn)
        lvls[D]["v2"] = lvl_v2(rf, mb)
        lvls[D]["v3"] = lvl_v3(rf, mb)
        hot = RP.hot_theme_codes(prev_d) if prev_d else set()
        cands = {}
        for c in mn:
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            f = RP.feats(hist.get(c, []), D)
            if f:
                f["hot"] = c in hot
                cands[c] = f
        picks = {}
        for rv in ("v2", "v3"):
            lvl = lvls[D][rv]
            for tier, fn in (("base", ok_base), ("single", ok_single)):
                best = None
                for c, f in cands.items():
                    if not fn(f, lvl):
                        continue
                    if best is None or score(f) > best[0]:
                        best = (score(f), c)
                p = None
                if best:
                    c = best[1]
                    ent = next((mn[c][hh] for hh in sorted(mn[c]) if hh >= "09:42"), None)
                    if ent is not None:
                        p = {"code": c, "buy": float(ent["open"])}
                picks[(rv, tier)] = p
        bought_any = {}
        for key, st in states.items():
            bought = False
            if st["pos"]:
                pos = st["pos"]
                ex = RP.exit_with(mn, pos["code"], pos["buy"])
                if ex:
                    ret = (ex["sell"] * (1 - 0.0003) / (pos["buy"] * (1 + 0.0003)) - 1) * 100
                    st["cash"] += pos["qty"] * ex["sell"] * (1 - 0.0003)
                    st["rows"].append({**pos, **ex, "ret": ret, "sell_date": D})
                    st["pos"] = None
            d0 = st["main"].get(D)
            if d0:
                qty = int(st["cash"] / (d0["buy"] * 100)) * 100
                if qty >= 100:
                    st["cash"] -= qty * d0["buy"] * (1 + 0.0003)
                    st["pos"] = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty}
                    bought = True
            elif st["fill"] and st["frac"] > 0:
                p = picks.get(st["fill"])
                if p:
                    qty = int(st["cash"] * st["frac"] / (p["buy"] * 100)) * 100
                    if qty >= 100:
                        st["cash"] -= qty * p["buy"] * (1 + 0.0003)
                        st["pos"] = {"kind": "fill", "code": p["code"], "buy": p["buy"], "qty": qty}
                        bought = True
            if not bought:
                st["empty"] += 1
        prev_d = D
    print("市况分布 v2:", {k: sum(1 for d in ds if lvls[d]['v2'] == k) for k in ("高潮", "冰点", "退潮", "强", "中性")}, flush=True)
    print("市况分布 v3:", {k: sum(1 for d in ds if lvls[d]['v3'] == k) for k in ("高潮", "冰点", "退潮", "强", "中性")}, flush=True)
    rows_out = []
    for key, st in states.items():
        cash = st["cash"]
        if st["pos"]:
            close = float((R.dr(ds[-1]).get(R.sym(st["pos"]["code"])) or {}).get("close") or 0)
            if close > 0:
                cash += st["pos"]["qty"] * close
        rets = [r["ret"] for r in st["rows"]]
        main_r = [r["ret"] for r in st["rows"] if r["kind"] == "main"]
        fill_r = [r["ret"] for r in st["rows"] if r["kind"] == "fill"]
        row = {"key": key, "mult": cash / 100000,
               "n": len(rets), "win": sum(v > 0 for v in rets) / len(rets) * 100 if rets else None,
               "avg": ST.fmean(rets) if rets else None,
               "main_n": len(main_r), "main_win": sum(v > 0 for v in main_r) / len(main_r) * 100 if main_r else None,
               "main_avg": ST.fmean(main_r) if main_r else None,
               "fill_n": len(fill_r), "fill_win": sum(v > 0 for v in fill_r) / len(fill_r) * 100 if fill_r else None,
               "fill_avg": ST.fmean(fill_r) if fill_r else None, "empty": st["empty"]}
        rows_out.append(row)
        print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in row.items()}, ensure_ascii=False), flush=True)
    (ROOT / "results/live/multi_round_20261203.json").write_text(json.dumps(rows_out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("WROTE results/live/multi_round_20261203.json", flush=True)


if __name__ == "__main__":
    main()
