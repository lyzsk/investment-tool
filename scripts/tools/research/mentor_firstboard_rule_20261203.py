# -*- coding: utf-8 -*-
"""mentor_firstboard_rule_20261203.py — 空仓日"昨日首板早盘回踩"信号（零 token）。

来源：空仓日导师腿 prev_board=1 组 统一T+1 胜89.7%/均+4.97%（去重前），无板组仅+0.06%。
规则：仅当主链（V3）当天全天无过闸买入卡时启用，全仓。
  候选：昨日首板（昨收=涨停 且 前一日非涨停）；昨日成交额>1亿；
  入场：09:41–10:00 第一根 涨幅∈[-5%,+3%] 的分钟 open（不追高，无满足则放弃）；
  卖出：T+1 09:30–09:40:59（-6%/+8%回落2%/截止）。
对照：V3 无补位 vs V3+首板补位；附 去重后导师首板腿统计。
"""
import csv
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
EMPTY = ["2026-10-26", "2026-10-28", "2026-10-29", "2026-11-03", "2026-11-06", "2026-11-12",
         "2026-11-13", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-25", "2026-11-27"]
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


def dedup_stats():
    rows = {}
    with (ROOT / "results/live/mentor_leg_full2_20261202.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["ledger"] in FIVE and r["is_cb"] == "False" and r["d"] in EMPTY and r["prev_board"] == "1":
                rows.setdefault((r["d"], r["code"]), r)
    print("去重后首板腿 n=", len(rows), flush=True)
    for (d, c), r in sorted(rows.items()):
        print(f"  {d} {c} {r['ledger']} bp{r['bp']} ret{float(r['ret']):+.1f}%", flush=True)


def main():
    dedup_stats()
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
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))

    def firstboard(D):
        out = {}
        for c, series in hist.items():
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            prev = [(d, r) for d, r in series if d < D][-2:]
            if len(prev) < 2:
                continue
            (d1, r1), (d2, r2) = prev[0], prev[1]
            lu1 = float(r2.get("limitUp") or 0)
            lu0 = float(r1.get("limitUp") or 0)
            if lu1 > 0 and float(r2.get("close") or 0) >= lu1 - 0.005 and not (lu0 > 0 and float(r1.get("close") or 0) >= lu0 - 0.005):
                amt = float(r2.get("amount") or 0)
                if amt > 1e8:
                    run20 = 0.0
                    past = [(d, r) for d, r in series if d < D][-21:-1]
                    if past and float(past[0][1].get("close") or 0) > 0:
                        run20 = (float(r2["close"]) / float(past[0][1]["close"]) - 1) * 100
                    out[c] = {"amt": amt, "run20": run20, "lu": lu1}
        return out

    def fill_pick(D, mode="all"):
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        fb = firstboard(D)
        pd = days[days.index(D) - 1] if days.index(D) > 0 else None
        mn_prev = RP.load_minute(pd) if pd else {}
        best = None
        for c, meta in fb.items():
            if mode in ("amt", "amt_notail") and not (3e8 <= meta["amt"] < 1e9):
                continue
            if mode == "amt_run" and not (3e8 <= meta["amt"] < 1e9 and meta["run20"] > 50):
                continue
            if mode in ("notail", "amt_notail"):
                # 剔除尾盘板（首板日 >=14:00 才封板：次日 open 仅+0.48%，一日游特征）
                lu = meta.get("lu") or 0
                seal = None
                for hm, b in (mn_prev.get(c) or {}).items():
                    if lu > 0 and float(b["close"]) >= lu - 0.005:
                        seal = hm
                        break
                if seal is not None and seal >= "14:00":
                    continue
            bars = mn.get(c) or {}
            pc = float((kd.get(c) or {}).get("preClose") or 0)
            if pc <= 0:
                continue
            for hm in sorted(bars):
                if not ("09:41" <= hm <= "10:00"):
                    continue
                pct = (float(bars[hm]["close"]) / pc - 1) * 100
                if -5.0 <= pct <= 3.0:
                    amt = float(bars[hm].get("amount") or 0)
                    if best is None or amt > best[0]:
                        best = (amt, c, float(bars[hm]["open"]), hm)
                    break
        return best

    def run(mode=None):
        cash, pos, rows, empty = 100000.0, None, [], 0
        curve = []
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
            elif mode:
                fp = fill_pick(D, mode)
                if fp:
                    amt, c, b, hm = fp
                    qty = int(cash / (b * 100)) * 100
                    if qty >= 100:
                        cash -= qty * b * (1 + R.FEE)
                        pos = {"kind": "fill", "code": c, "buy": b, "qty": qty, "D": D, "hm": hm}
                        bought = True
            if not bought:
                empty += 1
            if pos:
                _cl = float((R.dr(D).get(R.sym(pos["code"])) or {}).get("close") or 0)
                curve.append((D, cash + pos["qty"] * _cl if _cl > 0 else cash))
            else:
                curve.append((D, cash))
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
              "fill_win": round(sum(1 for r in fr if r["ret"] > 0) / len(fr) * 100, 1) if fr else None,
              "curve": curve}
        for r in fr:
            print(f"   补 {r['D']} {r['code']} {r.get('hm')} buy{r['buy']:.2f} ret{r['ret']:+.1f}%", flush=True)
        return st

    base = run(None)
    print("V3       ", json.dumps({k: v for k, v in base.items() if k != "curve"}, ensure_ascii=False), flush=True)
    curves = {"V3不补位": base["curve"]}
    for m in ("all", "amt", "notail", "amt_notail"):
        st_ = run(m)
        print(f"V3+首板[{m}]", json.dumps({k: v for k, v in st_.items() if k != "curve"}, ensure_ascii=False), flush=True)
        curves[{"all": "首板全部", "amt": "成交额3-10亿", "notail": "剔尾盘板", "amt_notail": "成交额+剔尾盘"}[m]] = st_["curve"]

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(13, 7), facecolor="#0e1117")
    ax.set_facecolor("#0e1117")
    for sp in ax.spines.values():
        sp.set_color("#37474f")
    ax.tick_params(colors="#bdbdbd")
    ax.grid(alpha=0.12, color="#546e7a")
    colors = {"V3不补位": "#ffd54f", "首板全部": "#ef5350", "剔尾盘板": "#4fc3f7",
              "成交额3-10亿": "#ba68c8", "成交额+剔尾盘": "#81c784"}
    for name, curve in curves.items():
        ax.plot(range(len(curve)), [v for _, v in curve], lw=2, color=colors[name],
                label=f"{name} {curve[-1][1] / 100000:.3f}x")
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_xticks(range(len(ds)))
    ax.set_xticklabels([d[5:] for d in ds], rotation=60, fontsize=7)
    ax.set_title("首板补位对比 · 10/26–12/03 · 起点10万（逐日收盘估值）", color="#e0e0e0", fontsize=13)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.legend(facecolor="#0e1117", edgecolor="#37474f", labelcolor="#e0e0e0")
    fig.tight_layout()
    out = ROOT / "results/live/firstboard_curves_20261203.png"
    fig.savefig(out, dpi=130, facecolor="#0e1117")
    print("WROTE", out, flush=True)


if __name__ == "__main__":
    main()
