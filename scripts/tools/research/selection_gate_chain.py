# -*- coding: utf-8 -*-
"""把选股层候选放进 1分钟09:41第1张、固定09:41卖出的实际复利链验证。"""
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402
import pool_picker_audit as P  # noqa: E402
R = X.R
X.FIXED_SELL_END = "09:41"


def main():
    ds = R.days(X.START, X.END)
    grouped = {d: [] for d in ds}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in grouped:
            grouped[e["D"]].append(e)
    R._EVENTS.update(grouped)
    prev = set()
    for d in ds:
        cur = {x["code"] for x in grouped[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur
    cache = {}
    for d in ds:
        pr, _ = P.pool_states(d)
        cache[d] = {"picker_rows": pr,
                    "tags": set().union(R.tags(d, "liuyiqing"), R.tags(d, "zhiyingjuexin"), R.tags(d, "lianghuaxiaohao"), R.tags(d, "zuoshoudeirong"), R.tags(d, "xingjianye")),
                    "board": R.prev_board(d, X.END), "lhb": R.S._lhb_prev_map(d)}

    def info(d, e):
        c = e["code"]
        return {"picker": c in P.member_at(cache[d]["picker_rows"], c, e["available_t"]),
                "mentor": c in cache[d]["tags"], "board": cache[d]["board"].get(c, 0),
                "lhb": cache[d]["lhb"].get(c, 0)}

    variants = {
        "基准(不加选股闸)": None,
        "仅Picker": lambda d, e: info(d, e)["picker"],
        "仅导师标签": lambda d, e: info(d, e)["mentor"],
        "Picker且导师标签": lambda d, e: info(d, e)["picker"] and info(d, e)["mentor"],
        "昨板≥2": lambda d, e: info(d, e)["board"] >= 2,
        "LHB净买": lambda d, e: info(d, e)["lhb"] > 0,
        "导师或昨板≥2": lambda d, e: info(d, e)["mentor"] or info(d, e)["board"] >= 2,
        "新规则直通；旧票需Picker且导师": lambda d, e: e.get("new") == 1 or (info(d, e)["picker"] and info(d, e)["mentor"]),
        "新规则直通；旧票需导师": lambda d, e: e.get("new") == 1 or info(d, e)["mentor"],
    }
    results = {}
    for name, pred in variants.items():
        res = X.sim(ds, 1, "09:41", 1, "15:00", predicate=pred)
        results[name] = X.stats(res, len(ds))
    md = ["# 选股层候选放进实际复利链验证", "",
          "> 1分钟09:41–09:42第1张，无则全天顺延；所有交易T+1固定09:30–09:41卖出；-6%止损/+8%回落2%。", "",
          "| 方案 | n | 未卖 | 胜率% | 均% | 总收益% | 日均% | 最差% | 空仓日 | 前段n/均% | 后段n/均% |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    def f(v):
        return "-" if v is None else f"{v:+.2f}"
    for name, s in results.items():
        md.append(f"| {name} | {s['n']} | {s['open']} | {f(s['win'])} | {f(s['avg'])} | {f(s['total_pct'])} | {f(s['daily_pct'])} | {f(s['worst'])} | {s['no_signal_days']} | {s['early']['n']}/{f(s['early']['avg'])} | {s['late']['n']}/{f(s['late']['avg'])} |")
    md += ["", "> 选股闸会减少交易并改变顺延链，不能把单事件胜率提升直接当成组合收益提升。", ""]
    md += ["## 消融：拿掉最好的两笔", ""]
    for name in ("基准(不加选股闸)", "新规则直通；旧票需导师"):
        res = X.sim(ds, 1, "09:41", 1, "15:00", predicate=variants[name])
        rr = sorted((r["ret_net"] for r in res["rows"] if r["status"] == "closed"), reverse=True)
        remain = rr[2:]
        mult_without = res["mult"]
        for v in rr[:2]:
            mult_without /= 1 + v / 100
        md.append(f"- {name}：原均 {statistics.fmean(rr):+.2f}%；去最好2笔后 n{len(remain)} 均 {statistics.fmean(remain):+.2f}%、胜率 {sum(x>0 for x in remain)/len(remain)*100:.1f}%、约 {mult_without:.3f}x（仍含未卖）。")
    md.append("")
    out = ROOT / "results/live/selection_gate_chain_20261203.md"
    out.write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md[:18]))
    print("WROTE", out)


if __name__ == "__main__":
    main()
