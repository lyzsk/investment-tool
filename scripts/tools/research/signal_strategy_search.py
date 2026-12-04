# -*- coding: utf-8 -*-
"""12/03 实盘口径策略搜索：m分钟固定档第N张【买入】，不足/买不进则顺延。
卖出：T+1 09:30~实际买入档开始，窗口内 -6%止损 / +8%武装后峰值回落2%，未触发才截止退出；先卖后买；全仓复利。
结果不过滤空仓偏好，分别比较早盘、10:30前、全天顺延。
"""
import collections
import csv
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_granularity_replay as R  # noqa: E402

R.EVENT_START = "09:30:00"
R.EVENT_END = "14:57:00"
R.NEW_END = "14:56:59"
R.ALL_DAY_NEW = True
R.VISIBLE_LAG_S = 9
STOP = 6.0
FIXED_SELL_END = None  # 默认卖到实际买入档开始；固定09:41循环实验由独立驱动设为09:41
START = "2026-10-26"
END = "2026-12-02"
WIDTHS = (1, 2, 3, 4, 5)
FALLBACKS = {"早盘至09:55": "09:55", "至10:30": "10:30", "全天": "15:00"}
SPLIT = "2026-11-09"
_BK = {}


def session_buckets(width):
    out = []
    for lo, hi in ((9 * 60 + 30, 11 * 60 + 30), (13 * 60, 15 * 60)):
        a = lo
        while a < hi:
            b = min(a + width, hi)
            out.append((R.min_to_hm(a), R.min_to_hm(b)))
            a = b
    return out


def bucketed(d, width):
    key = (d, width)
    if key in _BK:
        return _BK[key]
    bs = session_buckets(width)
    out = {a: [] for a, _ in bs}
    for e in R.events(d, END):
        for a, b in bs:
            if a <= e["available_t"] < b:
                out[a].append(e)
                break
    for a in out:
        seen, ded = set(), []
        for e in sorted(out[a], key=lambda x: (x["available_t"], x["code"], -x["new"], x["sig"])):
            if e["code"] in seen:
                continue
            seen.add(e["code"])
            ded.append(e)
        out[a] = ded
    _BK[key] = out
    return out


def sell_plan(d, pos):
    """T+1 09:30~买入档开始：-6%止损 / +8%武装后峰值回落2%；未触发则截止分钟退出。
    分钟高低无法知道先后顺序，止盈止损同分钟时取更保守的止损；实盘 watcher 用3秒盘口。
    """
    bars = R.mn(d).get(R.sym(pos["code"])) or {}
    win = sorted((t, b) for t, b in bars.items() if "09:30" <= t <= pos["sell_end"])
    if not win:
        return R.sell_position(d, pos, STOP)
    bp = pos["buy_px"]
    stop = bp * (1 - STOP / 100)
    activation = bp * 1.08
    armed, peak = False, 0.0
    for i, (t, b) in enumerate(win):
        try:
            op = float(b.get("open") or b.get("close") or 0)
            hi = float(b.get("high") or op)
            lo = float(b.get("low") or op)
            cl = float(b.get("close") or op)
        except (TypeError, ValueError):
            continue
        if op <= 0:
            continue
        # 开盘先成交：低开穿透止损/已武装后的低开回落，都按真实可见开盘价。
        if op <= stop:
            return {"sell_px": op, "sell_t": t + ":00" if i == 0 else t + ":01", "available": t + ":00" if i == 0 else t + ":01", "why": "T+1低开止损" if i == 0 else "T+1止损", "fallback": 0}
        if op >= activation:
            armed, peak = True, max(peak, op)
        if armed and op <= peak * 0.98:
            return {"sell_px": op, "sell_t": t + ":01", "available": t + ":01", "why": "T+1冲高回落2%", "fallback": 0}
        # 同一分钟若既破止损又满足回落，取止损；否则高/低只用于近似触发。
        if lo <= stop:
            sp = min(op, stop)
            return {"sell_px": sp, "sell_t": t + ":59", "available": t + ":59", "why": "T+1止损", "fallback": 0}
        # 已武装时，用冲高前已知峰值判断回落；本分钟首次由 high 武装的，不当场用 low 倒推成交。
        known_peak = peak
        if armed and lo <= known_peak * 0.98:
            trigger = known_peak * 0.98
            return {"sell_px": trigger, "sell_t": t + ":59", "available": t + ":59", "why": "T+1冲高回落2%", "fallback": 0}
        if hi >= activation:
            armed, peak = True, max(peak, hi)
        if i == len(win) - 1:
            return {"sell_px": cl, "sell_t": t + ":59", "available": t + ":59", "why": "T+1窗口截止", "fallback": 0}
    raise RuntimeError(f"missing sell window {d} {pos['code']}")


def sim(ds, width, preferred, nth, fallback, predicate=None):
    cash, pos, rows = 100000.0, None, []
    no_signal_days = 0
    final_pre_buy = None
    skipped = collections.Counter()
    for i, d in enumerate(ds):
        after = "09:30:00"
        if pos:
            sp = sell_plan(d, pos)
            net = (sp["sell_px"] * (1 - R.FEE) / (pos["buy_px"] * (1 + R.FEE)) - 1) * 100
            cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
            rows.append({**pos, "sell_date": d, **sp, "ret_net": net, "equity": cash, "status": "closed"})
            after = sp["available"]
            pos = None
        ev = bucketed(d, width)
        bought = False
        for a, b in session_buckets(width):
            if a < preferred or a >= fallback:
                continue
            xs = [e for e in ev[a] if e["available_t"] >= after and (predicate is None or predicate(d, e))]
            if len(xs) < nth:
                continue
            for e in xs[nth - 1:]:  # 第N张买不进可试下一张；本档全买不进才顺延。
                f, why = R.next_fill(d, e)
                if not f:
                    skipped[why] += 1
                    continue
                qty = int(cash / (f["buy_px"] * 100)) * 100
                if qty < 100:
                    skipped["qty_lt_100"] += 1
                    continue
                if i == len(ds) - 1:
                    final_pre_buy = cash
                cash -= qty * f["buy_px"] * (1 + R.FEE)
                pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"],
                       "new": e["new"], "width": width, "preferred": preferred, "nth": nth,
                       "fallback": fallback, "bucket_start": a, "bucket_end": b, "sell_end": FIXED_SELL_END or a,
                       "signal_t": e["t"], "available_t": e["available_t"], "signal_px": e["px"],
                       **f, "qty": qty, "source": e["source"]}
                bought = True
                break
            if bought:
                break
        if not bought:
            no_signal_days += 1
    if pos:
        close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
        if close <= 0:
            raise RuntimeError(f"missing final close {pos['code']}")
        equity = cash + pos["qty"] * close
        rows.append({**pos, "sell_date": "待12/03", "sell_px": close, "sell_t": "待卖", "why": "持仓中",
                     "ret_net": (close / pos["buy_px"] / (1 + R.FEE) - 1) * 100,
                     "equity": equity, "status": "open", "fallback": pos["fallback"]})
    else:
        equity = cash
    return {"rows": rows, "equity": equity, "mult": equity / 100000,
            "closed_mult": final_pre_buy / 100000 if final_pre_buy is not None else equity / 100000,
            "no_signal_days": no_signal_days, "skipped": dict(skipped)}


def stats(res, ndays):
    closed = [r for r in res["rows"] if r["status"] == "closed"]
    rets = [r["ret_net"] for r in closed]
    early = [r["ret_net"] for r in closed if r["buy_date"] < SPLIT]
    late = [r["ret_net"] for r in closed if r["buy_date"] >= SPLIT]
    def agg(x):
        return {"n": len(x), "avg": statistics.fmean(x) if x else None,
                "win": sum(v > 0 for v in x) / len(x) * 100 if x else None}
    s = sorted(rets)
    return {"n": len(rets), "open": len(res["rows"]) - len(rets),
            "win": sum(x > 0 for x in rets) / len(rets) * 100 if rets else None,
            "avg": statistics.fmean(rets) if rets else None,
            "med": statistics.median(rets) if rets else None,
            "worst": s[0] if s else None, "best": s[-1] if s else None,
            "early": agg(early), "late": agg(late),
            "mult": res["mult"], "closed_mult": res["closed_mult"],
            "total_pct": (res["mult"] - 1) * 100,
            "daily_pct": (res["mult"] ** (1 / ndays) - 1) * 100 if res["mult"] > 0 else None,
            "closed_daily_pct": (res["closed_mult"] ** (1 / ndays) - 1) * 100 if res["closed_mult"] > 0 else None,
            "no_signal_days": res["no_signal_days"], "skipped": res["skipped"]}


def f(x):
    return "-" if x is None else f"{x:.2f}"


def main():
    R.S.load_yaml()
    ds = R.days(START, END)
    t0 = time.time()
    R.prepare(ds, END)
    # 保存统一事件，后续复跑不必再次补 grade。
    evrows = [e for d in ds for e in R.events(d, END)]
    evp = ROOT / "results/live/signal_strategy_events_20261203.jsonl"
    evp.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in evrows) + "\n", encoding="utf-8")
    print(f"events saved {len(evrows)} prepare_s={time.time()-t0:.1f}", flush=True)
    results = []
    for width in WIDTHS:
        starts = [a for a, _ in session_buckets(width) if a <= "09:55" and a < "10:00" and a + ":00" >= "09:30:00"]
        # 只搜索首个可买区域至09:55附近的固定首选档；09:30前无买入由卡片口径自动排除。
        for preferred in starts:
            if preferred < "09:30" or preferred > "09:55":
                continue
            for nth in (1, 2, 3):
                for flabel, fallback in FALLBACKS.items():
                    res = sim(ds, width, preferred, nth, fallback)
                    st = stats(res, len(ds))
                    results.append({"width": width, "preferred": preferred, "nth": nth,
                                    "fallback": flabel, **st, "result": res})
        print(f"search width={width} total={len(results)} elapsed={time.time()-t0:.1f}s", flush=True)
    # 稳健排序：先要求两段都有至少3笔，再最大化两段均值的较差者；相同时看倍数。
    def robust_key(x):
        ea, la = x["early"], x["late"]
        if ea["n"] < 3 or la["n"] < 3 or ea["avg"] is None or la["avg"] is None:
            return (-1e9, -1e9)
        return (min(ea["avg"], la["avg"]), x["mult"])
    ranked = sorted(results, key=robust_key, reverse=True)
    best = ranked[0]
    both_positive = [x for x in ranked if x["early"]["avg"] is not None and x["late"]["avg"] is not None
                     and x["early"]["avg"] > 0 and x["late"]["avg"] > 0 and x["early"]["n"] >= 3 and x["late"]["n"] >= 3]
    # 用户的实际目标优先：至少20笔、两段都为正、尽量0空仓；满足后再比总收益/胜率/最差。
    # 纯 min(前段均,后段均) 会让 n8、19天空仓的小样本排第一，只保留为研究对照。
    practical = [x for x in both_positive if x["n"] >= 20 and x["no_signal_days"] == 0]
    if practical:
        best = max(practical, key=lambda x: (x["mult"], x["win"], -(x["worst"] or -999)))
    elif both_positive:
        best = both_positive[0]
    summary = [{k: v for k, v in x.items() if k != "result"} for x in results]
    base = ROOT / "results/live/signal_strategy_search_20261203"
    base.with_suffix(".json").write_text(json.dumps({"start": START, "end": END, "days": ds, "stop": STOP,
        "split": SPLIT, "best": {k: v for k, v in best.items() if k != "result"}, "summary": summary}, ensure_ascii=False, indent=1), encoding="utf-8")
    # 只把最佳及排名前30写CSV，完整参数结果在JSON。
    top = sorted(results, key=lambda x: x["mult"], reverse=True)[:30]
    with base.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as fh:
        fields = ["width", "preferred", "nth", "fallback", "n", "open", "win", "avg", "med", "worst", "best",
                  "mult", "closed_mult", "total_pct", "daily_pct", "closed_daily_pct", "no_signal_days"]
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore"); w.writeheader()
        w.writerows(top)
    md = ["# 12/03 信号固定档策略搜索", "",
          f"> {START}~{END}，{len(ds)}日，-6%；T+1窗口=09:30~实际买入档开始，+8%武装回落2%或止损，未触发才截止退出；先卖后买；第N张不足/买不进顺延。", "",
          f"首选（先满足 n≥20、前后两段均正、0空仓日，再比总收益/胜率/最差）：**{best['width']}分钟 {best['preferred']}档 第{best['nth']}张，{best['fallback']}顺延**。",
          f"n={best['n']} 未卖={best['open']} 胜率={f(best['win'])}% 均={f(best['avg'])}% 总收益={f(best['total_pct'])}% 日均几何={f(best['daily_pct'])}% 剔除未卖={best['closed_mult']:.3f}x 空仓日={best['no_signal_days']}",
          f"前段 n{best['early']['n']} 均{f(best['early']['avg'])}%；后段 n{best['late']['n']} 均{f(best['late']['avg'])}%。", "",
          "## 稳健排序 Top20", "", "| m | 首选档 | 第N张 | 顺延 | n | 胜率% | 均% | 倍数 | 前段n/均% | 后段n/均% | 空仓日 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in ranked[:20]:
        md.append(f"| {x['width']} | {x['preferred']} | {x['nth']} | {x['fallback']} | {x['n']} | {f(x['win'])} | {f(x['avg'])} | {x['mult']:.3f}x | {x['early']['n']}/{f(x['early']['avg'])} | {x['late']['n']}/{f(x['late']['avg'])} | {x['no_signal_days']} |")
    md += ["", "## 最佳组合逐笔", "", "| 买入日 | 卖出日 | 股票 | 信号 | 新/旧 | 实际档 | 信号→可见→买分钟 | 买价 | 卖时 | 卖价 | 净收益% | 资金 | 卖法 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in best["result"]["rows"]:
        md.append(f"| {r['buy_date']} | {r['sell_date']} | {r['name']}({r['code']}) | {r['sig']} | {'新' if r['new'] else '旧'} | {r['bucket_start']}~{r['bucket_end']} | {r['signal_t']}→{r['available_t']}→{r['buy_bar']} | {r['buy_px']:.3f} | {r['sell_t']} | {r['sell_px']:.3f} | {r['ret_net']:+.2f}% | {r['equity']:.0f} | {r['why']} |")
    base.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")
    # 最佳组合交易CSV。
    with (ROOT / "results/live/signal_strategy_best_trades_20261203.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        fields = ["buy_date", "sell_date", "code", "name", "sig", "new", "bucket_start", "bucket_end", "signal_t",
                  "available_t", "buy_bar", "buy_px", "sell_t", "sell_px", "ret_net", "equity", "why", "source", "status"]
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(best["result"]["rows"])
    print("BEST", best["width"], best["preferred"], best["nth"], best["fallback"], flush=True)
    print(json.dumps({k: v for k, v in best.items() if k != "result"}, ensure_ascii=False), flush=True)
    print("BOTH_POSITIVE", len(both_positive), flush=True)
    print("WROTE", base.with_suffix(".md"), flush=True)


if __name__ == "__main__":
    main()
