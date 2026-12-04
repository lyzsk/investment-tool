# -*- coding: utf-8 -*-
"""regime_cell_search_20261204.py — 全候选信号的细粒度情境格穷举诊断（零token）。
先诊断独立候选T+1结果，不直接当组合收益；稳定格子之后必须再送互顶引擎。
"""
import collections
import csv
import itertools
import json
import math
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import current_live_asof_20261204 as M  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import signal_strategy_search as X  # noqa: E402
from regime_timeline_asof_20261204 import RegimeTimeline  # noqa: E402

OUT = ROOT / "results/_replay/regime_cell_search_20261204"
SPLIT = "2026-11-09"


def agg(vals):
    if not vals:
        return {"n": 0}
    s = sorted(vals)
    return {"n": len(vals), "win": round(sum(x > 0 for x in vals) / len(vals) * 100, 2),
            "avg": round(ST.fmean(vals), 3), "med": round(ST.median(vals), 3),
            "p10": round(s[max(0, math.ceil(0.1 * len(s)) - 1)], 3),
            "worst": round(min(vals), 3), "best": round(max(vals), 3)}


def minus5(t):
    sec = max(0, M._secs(t) - 300)
    return f"{sec // 3600:02d}:{sec // 3600 // 60:02d}:{sec % 60:02d}"


def binof(x, cuts, labels):
    if x is None:
        return "missing"
    for c, lab in zip(cuts, labels):
        if x < c:
            return lab
    return labels[-1]


def features(e, prev_stage, earlier, data):
    r = e["regime"]
    gz = (r.get("idx") or {}).get("sz399303")
    gz0 = (earlier.get("idx") or {}).get("sz399303")
    br0, seal0, zt0 = earlier.get("br"), earlier.get("seal"), earlier.get("zt")
    return {
        "sig": e["sig"],
        "slot": binof(e["available_t"][:5], ["09:41", "10:00", "10:30", "13:00"], ["09:35-09:41", "09:41-10", "10-10:30", "10:30-13", "午后"]),
        "stage": r["stage"], "prev_stage": prev_stage or "missing",
        "br": binof(r.get("br"), [0.3, 0.45, 0.6], ["<30%", "30-45%", "45-60%", ">=60%"]),
        "br_d5": binof(None if br0 is None or r.get("br") is None else (r["br"] - br0) * 100, [-5, 5], ["下降>5pp", "平稳", "上升>5pp"]),
        "seal": binof(r.get("seal"), [50, 65, 80], ["<50", "50-65", "65-80", ">=80"]),
        "seal_d5": binof(None if seal0 is None or r.get("seal") is None else r["seal"] - seal0, [-5, 5], ["下降>5pp", "平稳", "上升>5pp"]),
        "zt": binof(r.get("zt"), [20, 50], ["<20", "20-50", ">=50"]),
        "zt_d5": binof(None if zt0 is None or r.get("zt") is None else r["zt"] - zt0, [-5, 5], ["下降>5", "平稳", "上升>5"]),
        "gz": binof(gz, [-1, 0, 1], ["<-1%", "-1~0%", "0~1%", ">=1%"]),
        "gz_d5": binof(None if gz0 is None or gz is None else gz - gz0, [-0.3, 0.3], ["下降>0.3pp", "平稳", "上升>0.3pp"]),
        "max_board": binof(r.get("max_board"), [2, 4], ["0-1板", "2-3板", ">=4板"]),
        "market_theme": binof(r.get("top_theme_n"), [5, 15], ["<5", "5-15", ">=15"]),
        "candidate_theme": binof(data.theme.get((e["D"], e["code"], e["t"])) or 0, [3, 10], ["<3", "3-9", ">=10"]),
        "bear": binof(data.bear.get((e["D"], e["code"], e["t"])), [0.3, 0.4], ["<30%", "30-40%", "40-50%"]),
        "mentor": "导师" if e["code"] in data.tags[e["D"]] else "非导师",
    }


def main():
    M.DELIVERY_MODE = "actual"
    R.EVENT_START, R.EVENT_END, R.NEW_END = "09:30:00", "14:57:00", "14:56:59"
    R.ALL_DAY_NEW, R.VISIBLE_LAG_S = True, 9
    ds = R.days("2026-10-26", "2026-12-03")
    R.prepare(ds, "2026-12-03")
    M.load_event_cache()
    data = M.DayData(ds, need_dip=False)
    rt = RegimeTimeline()
    rows = []
    for i, d in enumerate(ds):
        ev, _, _ = data.candidates(d, include_new=False, dip_mode="none", regime=rt, route=False)
        prev_stage = rt.asof(ds[i - 1], "15:00:00")["stage"] if i else None
        for e in ev:
            if e.get("kind") != "old" or not e.get("odds_ok"):
                continue
            f, why = R.next_fill(d, e)
            if not f:
                continue
            if i + 1 < len(ds):
                nd = ds[i + 1]
                M.ensure_code_minutes(nd, e["code"])
                sp = X.sell_plan(nd, {"code": e["code"], "buy_px": f["buy_px"], "sell_end": "09:40"})
                ret = (sp["sell_px"] * (1 - R.FEE) / (f["buy_px"] * (1 + R.FEE)) - 1) * 100
            else:
                cl = float((R.dr(d).get(R.sym(e["code"])) or {})["close"])
                ret = (cl / f["buy_px"] / (1 + R.FEE) - 1) * 100
            earlier = rt.asof(d, minus5(e["t"]))
            rows.append({"D": d, "code": e["code"], "name": e["name"], "ret": ret,
                         **features(e, prev_stage, earlier, data)})
    assert len(rows) > 18, len(rows)
    families = {
        "sig": sorted({r["sig"] for r in rows}),
        "slot": ["09:35-09:41", "09:41-10", "10-10:30", "10:30-13", "午后"],
        "stage": sorted({r["stage"] for r in rows}), "prev_stage": sorted({r["prev_stage"] for r in rows}),
        "br": ["<30%", "30-45%", "45-60%", ">=60%"], "br_d5": ["下降>5pp", "平稳", "上升>5pp"],
        "seal": ["<50", "50-65", "65-80", ">=80"], "seal_d5": ["下降>5pp", "平稳", "上升>5pp"],
        "zt": ["<20", "20-50", ">=50"], "zt_d5": ["下降>5", "平稳", "上升>5"],
        "gz": ["<-1%", "-1~0%", "0~1%", ">=1%"], "gz_d5": ["下降>0.3pp", "平稳", "上升>0.3pp"],
        "max_board": ["0-1板", "2-3板", ">=4板"], "market_theme": ["<5", "5-15", ">=15"],
        "candidate_theme": ["<3", "3-9", ">=10"], "bear": ["<30%", "30-40%", "40-50%"],
        "mentor": ["导师", "非导师"],
    }
    predicates = [(fam, val, lambda r, f=fam, v=val: r[f] == v) for fam, vals in families.items() for val in vals]
    out, tested = [], 0
    for dim in (1, 2, 3):
        for combo in itertools.combinations(predicates, dim):
            if len({x[0] for x in combo}) != dim:
                continue
            tested += 1
            hit = [r for r in rows if all(p[2](r) for p in combo)]
            if len(hit) < 3:
                continue
            train = [r["ret"] for r in hit if r["D"] < SPLIT]
            test = [r["ret"] for r in hit if r["D"] >= SPLIT]
            a = agg([r["ret"] for r in hit])
            rec = {"cell": " & ".join(f"{x[0]}={x[1]}" for x in combo), "dim": dim,
                   **a, "train": agg(train), "test": agg(test)}
            rec["stable_sign"] = bool(train and test and ST.fmean(train) * ST.fmean(test) > 0)
            out.append(rec)
    out.sort(key=lambda x: (not x["stable_sign"], -x["n"], x["avg"]))
    stable = [x for x in out if x["stable_sign"] and x["n"] >= 8 and x["train"]["n"] >= 3 and x["test"]["n"] >= 3]
    candidates = sorted(stable, key=lambda x: -abs(x["avg"]) * math.sqrt(x["n"]))[:30]
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "cells.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        fields = ["cell", "dim", "n", "win", "avg", "med", "p10", "worst", "best", "stable_sign"]
        w = csv.DictWriter(fh, fieldnames=fields + ["train_json", "test_json"], extrasaction="ignore")
        w.writeheader()
        for x in out:
            w.writerow({**x, "train_json": json.dumps(x["train"], ensure_ascii=False), "test_json": json.dumps(x["test"], ensure_ascii=False)})
    (OUT / "candidate_signals.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps({"candidate_rows": len(rows), "tested_cells": tested,
            "reported_cells_n>=3": len(out), "stable_cells": len(stable), "candidates": candidates,
            "warning": "独立候选诊断，不是组合收益；n<20只作线索，需互顶引擎和前向验证"}, ensure_ascii=False, indent=1), encoding="utf-8")
    assert tested > 1000 and len(out) > 100
    print(json.dumps({"out": str(OUT), "candidate_rows": len(rows), "tested": tested,
                      "reported": len(out), "stable": len(stable), "top": candidates[:10]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
