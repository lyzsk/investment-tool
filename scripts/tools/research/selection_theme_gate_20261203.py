# -*- coding: utf-8 -*-
"""selection_theme_gate_20261203.py — 用已沉淀的题材/拓扑字段扩展买入闸（零 token）。

基线 V2：旧信号 + 5 导师闸。扩展（新增可达买入角度）：
  G1 = 导师 OR 该卡在 card_log 里 theme_role=='leader'
  G2 = 导师 OR theme_n >= 3
  G3 = 导师 OR (theme_role=='leader' 且 theme_stage 属于 发酵/新生/高低切·扩散)
题材字段来自每交易日 results/_live/<D>/card_log.jsonl（实盘当时算的，不是收盘后才有的）。
买卖：09:41档第1张/顺延全天、T+1 09:30–09:40:59(-6%/+8%回落2%)、全仓复利。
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

END = "2026-12-03"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")
LIVE_STAGES = {"发酵", "新生", "高低切/扩散"}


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
        out[(str(e.get("code")), str(e.get("t")))] = {
            "role": e.get("theme_role"), "n": e.get("theme_n"), "stage": e.get("theme_stage")}
    return out


def sim(ds, gate, label):
    cash, pos, rows, no_sig = 100000.0, None, [], 0
    tiers = {"gate": 0, "ext": 0}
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
            xs = [e for e in ev[a] if e["available_t"] >= after and e["new"] == 0 and gate(d, e)]
            for e in xs:
                f, why = R.next_fill(d, e)
                if not f:
                    continue
                qty = int(cash / (f["buy_px"] * 100)) * 100
                if qty < 100:
                    continue
                cash -= qty * f["buy_px"] * (1 + R.FEE)
                tier = "gate" if e["code"] in TAGS[d] else "ext"
                tiers[tier] += 1
                pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"], "new": 0,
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
    st = {"n": len(rets), "win": sum(x > 0 for x in rets) / len(rets) * 100 if rets else None,
          "avg": ST.fmean(rets), "mult": equity / 100000,
          "daily": ((equity / 100000) ** (1 / len(ds)) - 1) * 100, "no_sig": no_sig,
          "ext_n": len(ext), "ext_avg": ST.fmean([r["ret_net"] for r in ext]) if ext else None,
          "ext_win": (sum(1 for r in ext if r["ret_net"] > 0) / len(ext) * 100) if ext else None,
          "worst": min(rets) if rets else None}
    print(label, json.dumps(st, ensure_ascii=False), flush=True)
    return st, rows


TAGS = {}


def main():
    global TAGS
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
    TH = {d: theme_map(d) for d in ds}

    def tinfo(d, e):
        return TH[d].get((e["code"], e["t"])) or {}

    base = lambda d, e: e["code"] in TAGS[d]
    g1 = lambda d, e: e["code"] in TAGS[d] or tinfo(d, e).get("role") == "leader"
    g2 = lambda d, e: e["code"] in TAGS[d] or (tinfo(d, e).get("n") or 0) >= 3
    g3 = lambda d, e: e["code"] in TAGS[d] or (tinfo(d, e).get("role") == "leader" and tinfo(d, e).get("stage") in LIVE_STAGES)
    out = {}
    for label, g in (("V2导师", base), ("G1+题材龙头", g1), ("G2+题材家数≥3", g2), ("G3+龙头且发酵期", g3)):
        st, rows = sim(ds, g, label)
        out[label] = {"stats": st, "rows": rows}
    (ROOT / "results/live/selection_theme_gate_20261203.json").write_text(
        json.dumps({k: v["stats"] for k, v in out.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
    for label in ("G1+题材龙头", "G2+题材家数≥3", "G3+龙头且发酵期"):
        print("==", label, "新增买入:")
        for r in out[label]["rows"]:
            if r.get("tier") == "ext":
                print(f"  {r['buy_date']} {r['name']}({r['code']}) {r['sig']} {r['buy_bar']} {r['buy_px']:.2f}"
                      f" -> {r['sell_date']} {r['ret_net']:+.1f}% {r['why']}", flush=True)


if __name__ == "__main__":
    main()
