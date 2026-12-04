# -*- coding: utf-8 -*-
"""selection_fill_empty_20261203.py — 空仓日补位实验（零 token）。

主线 = V2（旧信号+5导师闸；新规则不可达剔除）。
空仓日兜底候选（只在当天没有过闸买入卡时启用）：
  F0 当日第一张旧买入卡（无闸）
  F1 当日第一张低吸类旧买入卡（S2/S4p/S4c/D1/D2/D3/L1）
  F2 当日第一张旧买入卡，且前一日情绪阶段非退潮/高潮
买卖口径同 V2：09:41档第1张/顺延全天、T+1 09:30–09:40:59(-6%/+8%回落2%)、全仓复利。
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
import sentiment_stage as SS  # noqa: E402

END = "2026-12-03"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")
DIP = {"S2", "S4p", "S4c", "D1", "D2", "D3", "L1"}


def sim(ds, gate, fallback):
    """fallback: None=不补位(纯V2)；'F0'/'F1'/'F2' = 空仓日兜底规则。"""
    cash, pos, rows, no_sig = 100000.0, None, [], 0
    stages = {d: SS.stage_of(SS.md_stats(SS.prev_md_day(d))) for d in ds}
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

        def try_pass(pred, tier):
            nonlocal cash, pos, bought
            for a, b in X.session_buckets(1):
                if a < "09:41" or a >= "15:00":
                    continue
                xs = [e for e in ev[a] if e["available_t"] >= after and e["new"] == 0 and pred(e)]
                for e in xs:
                    f, why = R.next_fill(d, e)
                    if not f:
                        continue
                    qty = int(cash / (f["buy_px"] * 100)) * 100
                    if qty < 100:
                        continue
                    cash -= qty * f["buy_px"] * (1 + R.FEE)
                    pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"],
                           "new": 0, "width": 1, "preferred": "09:41", "nth": 1,
                           "fallback": "15:00", "bucket_start": a, "bucket_end": b, "sell_end": "09:40",
                           "signal_t": e["t"], "available_t": e["available_t"], "signal_px": e["px"],
                           "tier": tier, **f, "qty": qty, "source": e["source"]}
                    bought = True
                    return

        try_pass(lambda e: gate(d, e), "gate")
        if not bought and fallback:
            if fallback == "F0":
                try_pass(lambda e: True, "F0")
            elif fallback == "F1":
                try_pass(lambda e: e["sig"] in DIP, "F1")
            elif fallback == "F2":
                try_pass(lambda e: stages.get(d) not in ("退潮", "高潮"), "F2")
        if not bought:
            no_sig += 1
    if pos:   # 最后一天持仓按收盘价记
        close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
        equity = cash + pos["qty"] * close
        rows.append({**pos, "sell_date": "待卖", "sell_px": close, "sell_t": "-", "why": "持仓中",
                     "ret_net": (close / pos["buy_px"] / (1 + R.FEE) - 1) * 100, "equity": equity, "status": "open"})
    else:
        equity = cash
    return {"rows": rows, "mult": equity / 100000, "no_signal_days": no_sig}


def stats(res, ndays):
    cl = [r for r in res["rows"] if r["status"] == "closed"]
    rets = [r["ret_net"] for r in cl]
    fb = [r for r in cl if r.get("tier") != "gate"]
    return {"n": len(rets), "win": sum(x > 0 for x in rets) / len(rets) * 100 if rets else None,
            "avg": ST.fmean(rets) if rets else None, "mult": res["mult"],
            "daily": (res["mult"] ** (1 / ndays) - 1) * 100,
            "no_sig": res["no_signal_days"], "fb_n": len(fb),
            "fb_avg": ST.fmean([r["ret_net"] for r in fb]) if fb else None,
            "fb_win": sum(1 for r in fb if r["ret_net"] > 0) / len(fb) * 100 if fb else None,
            "worst": min(rets) if rets else None, "best": max(rets) if rets else None}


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
    gate = lambda d, e: e["new"] == 0 and e["code"] in tags[d]
    out = {}
    for name, fb in (("V2纯闸", None), ("F0补第一张", "F0"), ("F1补低吸", "F1"), ("F2补非退潮高潮", "F2")):
        res = sim(ds, gate, fb)
        out[name] = {"stats": stats(res, len(ds)), "rows": res["rows"]}
        print(name, json.dumps(out[name]["stats"], ensure_ascii=False), flush=True)
    (ROOT / "results/live/selection_fill_empty_20261203.json").write_text(
        json.dumps({k: v["stats"] for k, v in out.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
    for name in ("F0补第一张", "F1补低吸", "F2补非退潮高潮"):
        print("==", name, "补位日:")
        for r in out[name]["rows"]:
            if r.get("tier") != "gate":
                print(f"  {r['buy_date']} {r['name']}({r['code']}) {r['sig']} {r['buy_bar']} {r['buy_px']:.2f}"
                      f" -> {r['sell_date']} {r['ret_net']:+.1f}% {r['why']}", flush=True)


if __name__ == "__main__":
    main()
