# -*- coding: utf-8 -*-
"""oversold_daily_chart_20261203.py — V3+超跌B / V3+超跌D 逐日 as-of 回放图（零 token）。

B = 60日跌30% + 缩量止跌 + 早盘企稳；D = B + 早盘净流入>0。
逐日表：日期/动作/股票/类型/买点(时间+价)/卖点(仅时间+价，默认T+1)/净收益/资金。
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
                    pick = {"code": e["code"], "buy": f["buy_px"], "name": e["name"], "sig": e["sig"], "bar": f["buy_bar"]}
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
                if mode == "D":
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
                    if best is None or amt > best[0]:
                        best = (amt, c, float(bars[hm]["open"]), drop, hm)
                    break
        return best

    def run(mode):
        cash, pos, rows_, daily, eqmap = 100000.0, None, [], [], {}
        for D in ds:
            mn_full = RP.load_minute(D)
            kd_full = RP.load_day(D)
            if pos:
                ex = RP.exit_with(mn_full, pos["code"], pos["buy"])
                if ex:
                    spx, sw = ex["sell"], ex["why"]
                    stime = "09:40:59" if sw == "T+1窗口截止" else "盘中"
                else:
                    sp = X.sell_plan(D, {"code": pos["code"], "buy_px": pos["buy"], "sell_end": "09:40"})
                    spx, sw, stime = sp["sell_px"], sp["why"], sp["sell_t"]
                ret = (spx * (1 - R.FEE) / (pos["buy"] * (1 + R.FEE)) - 1) * 100
                cash += pos["qty"] * spx * (1 - R.FEE)
                rows_.append({**pos, "ret": ret})
                for d0 in daily:
                    if d0["D"] == pos["D"]:
                        d0["sell"] = f"{sw} {spx:.2f}"
                        d0["ret"] = ret
                        d0["why"] = sw
                pos = None
            bought = False
            if DEC.get(D):
                d0 = DEC[D]
                qty = int(cash / (d0["buy"] * 100)) * 100
                if qty >= 100:
                    cash -= qty * d0["buy"] * (1 + R.FEE)
                    pos = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty, "D": D}
                    daily.append({"D": D, "act": "主链买入", "name": d0["name"], "kind": d0["sig"],
                                  "buy": f"{d0['bar']} {d0['buy']:.2f}", "sell": "", "ret": None, "why": ""})
                    bought = True
            else:
                fp = dip_pick(D, mode)
                if fp:
                    amt, c, b, drop, hm = fp
                    qty = int(cash / (b * 100)) * 100
                    if qty >= 100:
                        cash -= qty * b * (1 + R.FEE)
                        pos = {"kind": "fill", "code": c, "buy": b, "qty": qty, "D": D}
                        daily.append({"D": D, "act": "超跌买入", "name": names.get(c, c),
                                      "kind": f"60日{drop:.0f}%", "buy": f"{hm} {b:.2f}", "sell": "", "ret": None, "why": ""})
                        bought = True
            if not bought:
                daily.append({"D": D, "act": "空仓", "name": "-", "kind": "-", "buy": "-", "sell": "-", "ret": None, "why": ""})
            _cl = float((kd_full.get(pos["code"]) or {}).get("close") or 0) if pos else 0.0
            eqmap[D] = cash + (pos["qty"] * _cl if pos and _cl > 0 else 0.0)
        rets = [r["ret"] for r in rows_]
        st = {"mult": round(eqmap[ds[-1]] / 100000, 3), "n": len(rets),
              "win": round(sum(v > 0 for v in rets) / len(rets) * 100, 1) if rets else None,
              "daily": round(((eqmap[ds[-1]] / 100000) ** (1 / len(ds)) - 1) * 100, 2),
              "empty": sum(1 for d0 in daily if d0["act"] == "空仓")}
        (ROOT / f"results/live/oversold_{mode}_trades_20261203.json").write_text(
            json.dumps({"stats": st, "rows": rows_, "daily": daily}, ensure_ascii=False, indent=1), encoding="utf-8")
        return st, daily, eqmap

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    for mode, label in (("B", "V3+超跌B(60日跌30%+缩量止跌)"), ("D", "V3+超跌D(B+早盘净流入>0)")):
        st, daily, eqmap = run(mode)
        print(label, json.dumps(st, ensure_ascii=False), flush=True)
        fields = ["日期", "动作", "股票", "类型", "买点", "卖点(T+1)", "净收益", "资金"]
        rows_t = []
        for d0 in daily:
            rows_t.append([d0["D"], d0["act"], d0["name"], d0["kind"], d0["buy"], d0["sell"] or "-",
                           (f"{d0['ret']:+.1f}%" if d0["ret"] is not None else "-"),
                           f"{eqmap.get(d0['D'], 100000):.0f}"])
        fig = plt.figure(figsize=(15, 14), facecolor="#0e1117")
        gs = fig.add_gridspec(2, 1, height_ratios=[1, 2.3], hspace=0.06)
        ax = fig.add_subplot(gs[0])
        ax.set_facecolor("#0e1117")
        for sp in ax.spines.values():
            sp.set_color("#37474f")
        ax.tick_params(colors="#bdbdbd", labelsize=9)
        ax.grid(alpha=0.12, color="#546e7a")
        eqs = [eqmap.get(D, 100000.0) for D in ds]
        ax.plot(range(len(ds)), eqs, color="#81c784" if mode == "D" else "#4fc3f7", lw=2)
        ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
        ax.set_title(f"{label} · 09:41档 / T+1 09:40:59卖 · 10/26–{END[5:]}：{st['mult']:.3f}x / 胜{st['win']}% / 日均{st['daily']:+.2f}% / 空仓{st['empty']}日",
                     color="#e0e0e0", fontsize=12, pad=8)
        ax.set_ylabel("资金", color="#bdbdbd")
        ax.set_xticks(range(len(ds)))
        ax.set_xticklabels([d[5:] for d in ds], rotation=60, fontsize=7)
        axt = fig.add_subplot(gs[1])
        axt.axis("off")
        tbl = axt.table(cellText=rows_t, colLabels=fields, loc="center", cellLoc="center")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(8)
        tbl.scale(1, 1.45)
        for (rr, cc), cellobj in tbl.get_celld().items():
            cellobj.set_edgecolor("#37474f")
            cellobj.set_facecolor("#0e1117" if rr % 2 == 0 else "#141b26")
            cellobj.set_text_props(color="#e0e0e0")
            if rr == 0:
                cellobj.set_facecolor("#1c2533")
                cellobj.set_text_props(color="#ffd54f", weight="bold")
        fig.tight_layout()
        out = ROOT / f"results/live/oversold_{mode}_daily_20261203.png"
        fig.savefig(out, dpi=120, facecolor="#0e1117")
        print("WROTE", out, flush=True)


if __name__ == "__main__":
    main()
