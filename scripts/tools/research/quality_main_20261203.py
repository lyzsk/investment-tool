# -*- coding: utf-8 -*-
"""quality_main_20261203.py — 资金质量约束进主链 + 空仓补位 合并回测（零 token，10/26–12/03）。

基线 V0 = G2（旧信号 且 (5导师 或 题材家数>=3)），09:41档第1张/顺延，全仓复利，T+1 09:30–09:40:59。
变体（控制变量，一次只改一处）：
  V1 = V0 + 买入卡早盘阴量占比 ≤45%（分钟 09:30→信号时刻）
  V3 = V0 + 阴量 ≤50%
  V4 = 仅修 S3（其他卡不动；S3 卡要求 阴量≤45%）
  V5 = V0 但导师标签严格 T-1/T-2（现状实现没收 T-n）
  V2 = V1 + 空仓日市况沉淀补位（1/3 仓）
  V6 = V1 + 空仓日市况沉淀补位（全仓）
另输出：V1 相对 V0 被拦/被放的交易明细。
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


def bear_share(mn, c, t):
    bars = mn.get(R.sym(c)) or {}
    up = dn = 0.0
    for hm, b in bars.items():
        if hm > t[:5]:
            continue
        o, cl = float(b["open"]), float(b["close"])
        amt = float(b.get("amount") or 0)
        if cl >= o:
            up += amt
        else:
            dn += amt
    tot = up + dn
    return dn / tot if tot > 0 else 0.0


def tags_strict(d):
    out = set()
    p = ROOT / "results/_live" / d / "mentor_recent.json"
    if not p.exists():
        return out
    try:
        for c, v in (json.loads(p.read_text(encoding="utf-8")).get("codes") or {}).items():
            ts = [str(x) for x in (v.get("tags") or [])]
            if any(x.startswith(("导师T-1 ", "导师T-2 ")) for x in ts) \
               and any(x.split()[-1] in ("买", "持") for x in ts) \
               and any(x.split()[1] in FIVE for x in ts if len(x.split()) >= 3):
                out.add(str(c))
    except (OSError, ValueError, TypeError):
        pass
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
    strict = {d: tags_strict(d) for d in ds}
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
    bear = {}
    for d in ds:
        for e in R.events(d, END):
            bear[(d, e["code"], e["t"])] = bear_share(R.mn(d), e["code"], e["t"])

    def gate_base(d, e, use_strict=False):
        tg = strict[d] if use_strict else tags[d]
        return e["new"] == 0 and (e["code"] in tg or (theme.get((d, e["code"], e["t"])) or 0) >= 3)

    def qok(d, e, th):
        return bear.get((d, e["code"], e["t"]), 0.0) <= th

    variants = {
        "V0_G2": lambda d, e: gate_base(d, e),
        "V1_阴量45": lambda d, e: gate_base(d, e) and qok(d, e, 0.45),
        "V3_阴量50": lambda d, e: gate_base(d, e) and qok(d, e, 0.50),
        "V4_仅修S3": lambda d, e: gate_base(d, e) and (e["sig"] != "S3" or qok(d, e, 0.45)),
        "V5_严格T12": lambda d, e: gate_base(d, e, True),
    }
    # 每日主仓候选（按变体）
    def decide(pred):
        out = {}
        for d in ds:
            ev = X.bucketed(d, 1)
            pick = None
            for a, b in X.session_buckets(1):
                if a < "09:41" or a >= "15:00":
                    continue
                xs = [e for e in ev[a] if pred(d, e)]
                for e in xs:
                    f, why = R.next_fill(d, e)
                    if f:
                        pick = {"code": e["code"], "buy": f["buy_px"], "name": e["name"], "sig": e["sig"]}
                        break
                if pick:
                    break
            out[d] = pick
        return out

    DEC = {k: decide(v) for k, v in variants.items()}
    # 空仓日市况补位候选（v2/base，同一套）
    hist = MR.load_hist()
    fills = {}
    prev_d = None
    for D in ds:
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        mb = MR.max_board(hist, D)
        lvl = MR.lvl_v2(MR.raw_feats(D, kd, mn), mb)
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
        fills[D] = None
        if best:
            c = best[1]
            ent = next((mn[c][hh] for hh in sorted(mn[c]) if hh >= "09:42"), None)
            if ent is not None:
                fills[D] = {"code": c, "buy": float(ent["open"])}
        prev_d = D

    def run(dec, frac=0.0):
        cash, pos, rows, empty = 100000.0, None, [], 0
        for D in ds:
            if pos:
                sp = X.sell_plan(D, {"code": pos["code"], "buy_px": pos["buy"], "sell_end": "09:40"})
                ret = (sp["sell_px"] * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
                cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
                rows.append({**pos, "sell": sp["sell_px"], "why": sp["why"], "ret": ret, "sell_date": D})
                pos = None
            bought = False
            d0 = dec.get(D)
            if d0:
                qty = int(cash / (d0["buy"] * 100)) * 100
                if qty >= 100:
                    cash -= qty * d0["buy"] * (1 + R.FEE)
                    pos = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty,
                           "name": d0["name"], "sig": d0["sig"], "D": D}
                    bought = True
            elif frac > 0 and fills.get(D):
                f0 = fills[D]
                qty = int(cash * frac / (f0["buy"] * 100)) * 100
                if qty >= 100:
                    cash -= qty * f0["buy"] * (1 + R.FEE)
                    pos = {"kind": "fill", "code": f0["code"], "buy": f0["buy"], "qty": qty,
                           "name": f0["code"], "sig": "沉淀", "D": D}
                    bought = True
            if not bought:
                empty += 1
        if pos:
            close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
            if close > 0:
                cash += pos["qty"] * close
        return cash / 100000, rows, empty

    out = {}
    jobs = [("V0_G2", DEC["V0_G2"], 0.0), ("V1_阴量45", DEC["V1_阴量45"], 0.0),
            ("V3_阴量50", DEC["V3_阴量50"], 0.0), ("V4_仅修S3", DEC["V4_仅修S3"], 0.0),
            ("V5_严格T12", DEC["V5_严格T12"], 0.0),
            ("V2_阴量45+补1/3", DEC["V1_阴量45"], 1 / 3), ("V6_阴量45+补全仓", DEC["V1_阴量45"], 1.0),
            ("V7_阴量50+补1/3", DEC["V3_阴量50"], 1 / 3), ("V8_阴量50+补全仓", DEC["V3_阴量50"], 1.0)]
    for name, dec, frac in jobs:
        mult, rows, empty = run(dec, frac)
        rets = [r["ret"] for r in rows]
        main_r = [r["ret"] for r in rows if r["kind"] == "main"]
        fill_r = [r["ret"] for r in rows if r["kind"] == "fill"]
        st = {"mult": round(mult, 3), "n": len(rets),
              "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1) if rets else None,
              "avg": round(ST.fmean(rets), 2) if rets else None,
              "daily": round((mult ** (1 / len(ds)) - 1) * 100, 2),
              "worst": round(min(rets), 1) if rets else None, "empty": empty,
              "main_n": len(main_r), "main_win": round(sum(v > 0 for v in main_r) / len(main_r) * 100, 1) if main_r else None,
              "main_avg": round(ST.fmean(main_r), 2) if main_r else None,
              "fill_n": len(fill_r), "fill_avg": round(ST.fmean(fill_r), 2) if fill_r else None}
        out[name] = st
        print(name, json.dumps(st, ensure_ascii=False), flush=True)
        out[name + "_rows"] = rows
    # V1 vs V0 差异明细
    for nm in ("V1_阴量45", "V3_阴量50"):
        v0 = {(r["D"], r["code"]): r for r in out["V0_G2_rows"]}
        v1 = {(r["D"], r["code"]): r for r in out[nm + "_rows"]}
        print(f"== {nm} 拦掉的 V0 交易:", flush=True)
        for k, r in v0.items():
            if k not in v1:
                print(f"  {r['D']} {r['name']}({r['code']}) {r['sig']} {r['ret']:+.1f}%", flush=True)
        print(f"== {nm} 新增（顺延替代）:", flush=True)
        for k, r in v1.items():
            if k not in v0:
                print(f"  {r['D']} {r['name']}({r['code']}) {r['sig']} {r['ret']:+.1f}%", flush=True)
    (ROOT / "results/live/quality_main_20261203.json").write_text(json.dumps(
        {k: v for k, v in out.items() if not k.endswith("_rows")}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("WROTE results/live/quality_main_20261203.json", flush=True)


if __name__ == "__main__":
    main()
