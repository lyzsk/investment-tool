# -*- coding: utf-8 -*-
"""stage_optimized_backtest_20261203.py — 情绪阶段闸 v2：不空仓 + 股性/情境 + 弱市半仓 + 连亏降档。

bad day = 情绪阶段(退潮/高潮) 或 指数弱(09:41 level=weak) 或 连续2笔亏损：
  - 优先买"防御卡"：rel>=0（强于板块）+ amp5<=当日中位（低波动股性）+ sig 属于低吸类；
  - 没有防御卡就买第一张（不空仓），但只用 50% 仓位；
good day：第一张，满仓；T+1 卖到档前1分钟。
"""
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import sentiment_stage as SS  # noqa: E402
import sentiment_gate_backtest_20261203 as SG  # noqa: E402
import market_state_gate as MSG  # noqa: E402

R = X.R
OUT = ROOT / "results/live/stage_optimized_20261203"
DIP = {"S2", "S4a", "S4p", "S4c", "D1", "D2", "D3", "L1", "Z1", "N6", "N7"}


def sym(c):
    return ("sh" if str(c)[0] in "659" else "sz") + str(c)


def amp5(d, c, prev_days):
    vals = []
    for pd in prev_days:
        row = R.dr(pd).get(sym(c)) or {}
        try:
            pc, h, l = float(row["preClose"]), float(row["high"]), float(row["low"])
            if pc > 0:
                vals.append((h - l) / pc * 100)
        except (KeyError, TypeError, ValueError):
            pass
    return st.median(vals) if vals else 1.0


def sim_opt(ds, width, preferred, nth, fallback, bad_of, defensive, size_bad=0.5):
    cash, pos, rows, no_sig, final_pre_buy, losses = 100000.0, None, [], 0, None, 0
    for i, d in enumerate(ds):
        after = "09:30:00"
        if pos:
            sp = X.sell_plan(d, pos)
            net = (sp["sell_px"] * (1 - R.FEE) / (pos["buy_px"] * (1 + R.FEE)) - 1) * 100
            cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
            rows.append({**pos, "sell_date": d, **sp, "ret_net": net, "equity": cash, "status": "closed"})
            after = sp["available"]
            pos = None
            losses = losses + 1 if net < 0 else 0
        ev = X.bucketed(d, width)
        bad = bool(bad_of(d, losses))
        bought = False
        for a, b in X.session_buckets(width):
            if a < preferred or a >= fallback:
                continue
            xs = [e for e in ev[a] if e["available_t"] >= after]
            if bad:
                defs = [e for e in xs if defensive(d, e)]
                xs = defs or xs
            if len(xs) < nth:
                continue
            size = size_bad if bad else 1.0
            for e in xs[nth - 1:]:
                f, why = R.next_fill(d, e)
                if not f:
                    continue
                qty = int(cash * size / (f["buy_px"] * 100)) * 100
                if qty < 100:
                    continue
                if i == len(ds) - 1:
                    final_pre_buy = cash
                cash -= qty * f["buy_px"] * (1 + R.FEE)
                pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"],
                       "new": e["new"], "width": width, "preferred": preferred, "nth": nth,
                       "fallback": fallback, "bucket_start": a, "bucket_end": b, "sell_end": X.FIXED_SELL_END or a,
                       "signal_t": e["t"], "available_t": e["available_t"], "signal_px": e["px"],
                       **f, "qty": qty, "size": size, "source": e["source"]}
                bought = True
                break
            if bought:
                break
        if not bought:
            no_sig += 1
    if pos:
        close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
        equity = cash + pos["qty"] * close
        rows.append({**pos, "sell_date": "待12/03", "sell_px": close, "sell_t": "待卖", "why": "持仓中",
                     "ret_net": (close / pos["buy_px"] / (1 + R.FEE) - 1) * 100, "equity": equity, "status": "open"})
    else:
        equity = cash
    return {"rows": rows, "equity": equity, "mult": equity / 100000,
            "closed_mult": final_pre_buy / 100000 if final_pre_buy is not None else equity / 100000,
            "no_signal_days": no_sig, "skipped": {}}


def mdd(rows):
    eqs = [float(r["equity"]) for r in rows]
    peak = 0.0
    worst = 0.0
    for x in eqs:
        peak = max(peak, x)
        worst = min(worst, x / peak - 1)
    return worst * 100


def main():
    ds = R.days(X.START, X.END)
    events = []
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in ds:
            events.append(e)
    stages = {d: SS.stage_of(SS.md_stats(SS.prev_md_day(d))) for d in ds}
    panels = {d: SG.panel(d) for d in ds}
    idx_lv = {d: MSG.from_panel(d, "09:41:00").get("level", "neutral") for d in ds}
    prev = set()
    R._EVENTS.update({d: [e for e in events if e["D"] == d] for d in ds})
    for d in ds:
        cur = {x["code"] for x in R._EVENTS[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur
    feat = {}
    day_amp = {}
    for e in events:
        d, c, t = e["D"], e["code"], e["t"]
        row = R.dr(d).get(sym(c)) or {}
        try:
            pct = (float(e["px"]) / float(row["preClose"]) - 1) * 100
        except (KeyError, TypeError, ValueError):
            pct = 0.0
        ip = SG.idx_at(panels[d], SG.board_index(c), t)
        prev_days = ds[max(0, ds.index(d) - 5):ds.index(d)]
        a5 = amp5(d, c, prev_days)
        feat[(d, c, t, e["sig"])] = {"rel": pct - ip, "amp5": a5}
        day_amp.setdefault(d, []).append(a5)
    amp_med = {d: st.median(v) for d, v in day_amp.items() if v}

    def defensive(d, e):
        f = feat.get((d, e["code"], e["t"], e["sig"]))
        if not f:
            return False
        return f["rel"] >= 0 and f["amp5"] <= amp_med.get(d, 1e9) and e["sig"] in DIP

    def bad_of(d, losses):
        return stages.get(d) in ("退潮", "高潮") or idx_lv.get(d) == "weak" or losses >= 2

    X.FIXED_SELL_END = "09:40"
    base = X.sim(ds, 1, "09:41", 1, "15:00")
    stage = X.sim(ds, 1, "09:41", 1, "15:00", predicate=lambda d, e: stages.get(d) not in ("退潮", "高潮"))
    opt = sim_opt(ds, 1, "09:41", 1, "15:00", bad_of, defensive)

    out = {}
    for nm, res in (("base", base), ("stage", stage), ("opt", opt)):
        s = X.stats(res, len(ds))
        out[nm] = {**s, "mdd": mdd(res["rows"])}
        print(nm, json.dumps({k: out[nm][k] for k in ("n", "open", "win", "avg", "mult", "daily_pct", "early", "late", "no_signal_days", "mdd")}, ensure_ascii=False))
    OUT.with_suffix(".json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(13, 6), facecolor="#0e1117")
    ax.set_facecolor("#0e1117")
    for sp in ax.spines.values():
        sp.set_color("#37474f")
    ax.tick_params(colors="#bdbdbd")
    ax.grid(alpha=0.12, color="#546e7a")
    for nm, res, col, lab in (("base", base, "#546e7a", "无闸"), ("stage", stage, "#66bb6a", "情绪闸(空仓)"),
                              ("opt", opt, "#ffd54f", "优化:不空仓+股性+半仓")):
        eqs = [100000.0] + [float(r["equity"]) for r in res["rows"]]
        ax.plot(range(len(eqs)), eqs, color=col, lw=2, label=lab)
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_title("09:41固定档：无闸 vs 情绪闸 vs 优化（T+1卖到档前1分钟）", color="#e0e0e0", fontsize=12)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.legend(facecolor="#0e1117", edgecolor="#37474f", labelcolor="#e0e0e0")
    fig.tight_layout()
    png = ROOT / "results/live/stage_optimized_20261203.png"
    fig.savefig(png, dpi=130, facecolor="#0e1117")
    print("WROTE", png)
    print("WROTE", OUT.with_suffix(".json"))


if __name__ == "__main__":
    main()
