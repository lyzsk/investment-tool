# -*- coding: utf-8 -*-
"""oversold_dip_20261203.py — 空仓日"超跌低吸"信号（零 token）。

弱市盈利导师（梅月路/含笑/刘忆青）的打法=低吸超跌反弹，不是打板。
候选（日线，D 之前）：近 20 日跌幅≤-20%（A 档）或近 60 日跌幅≤-30%（B 档）；
  昨日 |涨跌|<4%（止跌）、昨日量<20 日均量（缩量）、昨日非跌停；
入场：09:41–10:00 涨幅[-2%,+3%] 第一根分钟 open；全仓；T+1 09:30–09:40:59 卖。
变体 C=A+昨日锤子（下影≥2×实体）。
主链 V3 全天无卡才启用。对照：V3 不补位。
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
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))

    def dip_pick(D, mode):
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        best = None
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
                if mode in ("B", "D", "E"):
                    base = series[-60][1] if len(series) >= 60 else series[0][1]
                    drop = (float(last["close"]) / float(base["close"]) - 1) * 100
                    ok = drop <= -30
                else:
                    base = series[-20][1]
                    drop = (float(last["close"]) / float(base["close"]) - 1) * 100
                    ok = drop <= -20
                if not ok:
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
                if mode == "C":
                    o, h, l, cl = float(last["open"]), float(last["high"]), float(last["low"]), float(last["close"])
                    body = abs(cl - o)
                    if (min(o, cl) - l) < 2 * body:
                        continue
                if mode in ("D", "E"):
                    # 早盘资金净流入（分钟阳量金额-阴量金额）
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
                    if mode == "D" and up - dn <= 0:
                        continue
                    if mode == "E":
                        amts = [float(r.get("amount") or 0) for _, r in series[-20:]]
                        avg_amt = ST.fmean(amts) if amts else 0
                        if avg_amt >= 5e8 or (up - dn) <= 1e8:   # 小盘(日均额<5亿) + 早盘净流入>1亿
                            continue
            except (TypeError, ValueError, KeyError):
                continue
            bars2 = mn.get(c) or {}
            for hm in sorted(bars2):
                if not ("09:41" <= hm <= "10:00"):
                    continue
                pct = (float(bars2[hm]["close"]) / pc - 1) * 100
                if -2.0 <= pct <= 3.0:
                    amt = float(bars2[hm].get("amount") or 0)
                    if best is None or amt > best[0]:
                        best = (amt, c, float(bars2[hm]["open"]), drop)
                    break
        return best

    def run(mode):
        cash, pos, rows_, empty = 100000.0, None, [], 0
        curve = []
        for D in ds:
            if pos:
                sp = X.sell_plan(D, {"code": pos["code"], "buy_px": pos["buy"], "sell_end": "09:40"})
                ret = (sp["sell_px"] * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
                cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
                rows_.append({**pos, "ret": ret})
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
                fp = dip_pick(D, mode)
                if fp:
                    amt, c, b, drop = fp
                    qty = int(cash / (b * 100)) * 100
                    if qty >= 100:
                        cash -= qty * b * (1 + R.FEE)
                        pos = {"kind": "fill", "code": c, "buy": b, "qty": qty, "D": D, "drop": drop}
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
        rets = [r["ret"] for r in rows_]
        fr = [r for r in rows_ if r["kind"] == "fill"]
        st = {"mult": round(cash / 100000, 3), "n": len(rets),
              "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1) if rets else None,
              "avg": round(ST.fmean(rets), 2) if rets else None,
              "daily": round(((cash / 100000) ** (1 / len(ds)) - 1) * 100, 2),
              "worst": round(min(rets), 1) if rets else None, "empty": empty,
              "fill_n": len(fr), "fill_avg": round(ST.fmean([r["ret"] for r in fr]), 2) if fr else None,
              "fill_win": round(sum(1 for r in fr if r["ret"] > 0) / len(fr) * 100, 1) if fr else None,
              "curve": curve}
        for r in fr:
            print(f"   补 {r['D']} {r['code']} 跌{r.get('drop'):.0f}% buy{r['buy']:.2f} ret{r['ret']:+.1f}%", flush=True)
        return st

    results = {}
    for m in (None, "A", "B", "C", "D", "E"):
        results[m] = run(m)
        print(f"V3+超跌[{m}]", json.dumps({k: v for k, v in results[m].items() if k != "curve"}, ensure_ascii=False), flush=True)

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
    for m, nm, col in ((None, "V3不补位", "#ffd54f"), ("B", "超跌60日-30%", "#4fc3f7"), ("D", "超跌+早盘净流入>0", "#81c784")):
        cv = results[m]["curve"]
        ax.plot(range(len(cv)), [v for _, v in cv], lw=2, color=col, label=f"{nm} {cv[-1][1] / 100000:.3f}x")
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_xticks(range(len(ds)))
    ax.set_xticklabels([d[5:] for d in ds], rotation=60, fontsize=7)
    ax.set_title("空仓日超跌低吸补位 · 10/26–12/03 · 起点10万（逐日收盘估值）", color="#e0e0e0", fontsize=13)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.legend(facecolor="#0e1117", edgecolor="#37474f", labelcolor="#e0e0e0")
    fig.tight_layout()
    out = ROOT / "results/live/oversold_dip_curves_20261203.png"
    fig.savefig(out, dpi=130, facecolor="#0e1117")
    print("WROTE", out, flush=True)


if __name__ == "__main__":
    main()
