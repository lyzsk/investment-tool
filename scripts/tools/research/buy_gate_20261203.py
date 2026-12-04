# -*- coding: utf-8 -*-
"""12/03 买入端市况闸研究（as-of，动态/预测/参照）。

思路：
- 参照：个股相对其板块指数（SH/SZ/CYB/KC50/GZ2000）的强弱 rel、市场指数 idx、日内位置 pos；
- 动态：pct/近5日振幅 dyn、每日重训 + 训练集标准化 + 滚动阈值；
- 预测：标签 = T+1 开盘缺口 > -2%（避开低开止损），walk-forward logistic，只用 D 日之前样本训练。
回测：10/26-12/02，T+1 卖到买档前1分钟（09:41 档=09:40:59），1-5分钟固定档第1张，全天顺延。
零 token。
"""
import csv
import json
import math
import statistics as st
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
import sys
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_granularity_replay as R  # noqa: E402
import signal_strategy_search as X  # noqa: E402

OUT = ROOT / "results/live/buy_gate_20261203"
EV = ROOT / "results/live/signal_strategy_events_20261203.jsonl"
LABEL_GAP = -2.0   # T+1 开盘缺口 > -2% 记正样本（避开低开止损）


def sym(c):
    return ("sh" if str(c)[0] in "659" else "sz") + str(c)


def board_index(code):
    c = str(code)
    if c.startswith(("300", "301")):
        return "CYB"
    if c.startswith(("688", "689")):
        return "KC50"
    if c.startswith(("8", "4")):
        return "GZ2000"
    if c.startswith("6"):
        return "SH"
    return "SZ"


def limit_pct(code, name=""):
    c = str(code)
    if "ST" in (name or ""):
        return 5.0 if not c.startswith(("300", "301", "688", "689")) else 20.0
    if c.startswith(("300", "301", "688", "689")):
        return 20.0
    if c.startswith(("8", "4")):
        return 30.0
    return 10.0


def pos_frac(bars, t, px):
    """截至信号分钟的日内位置 (px-low)/(high-low)"""
    if not bars:
        return 0.5
    hi = lo = None
    for m, b in sorted(bars.items()):
        if m > t[:5]:
            break
        try:
            h, l = float(b.get("high") or 0), float(b.get("low") or 0)
        except (TypeError, ValueError):
            continue
        if h <= 0 or l <= 0:
            continue
        hi = h if hi is None else max(hi, h)
        lo = l if lo is None else min(lo, l)
    if hi is None or hi <= lo:
        return 0.5
    return max(0.0, min(1.0, (px - lo) / (hi - lo)))


def amp5(d, code, prev_days):
    vals = []
    for pd in prev_days:
        row = R.dr(pd).get(sym(code)) or {}
        try:
            pc, h, l = float(row["preClose"]), float(row["high"]), float(row["low"])
            if pc > 0:
                vals.append((h - l) / pc * 100)
        except (KeyError, TypeError, ValueError):
            pass
    return st.median(vals) if vals else 1.0


def panel_index(d):
    """day -> {(k,t): pct}"""
    out = {}
    f = ROOT / "downloads/market" / d / "panel_minute.jsonl"
    if f.exists():
        for l in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            k, t, p = r.get("k"), (r.get("t") or "")[:5], r.get("pct")
            if k and t and p is not None:
                out[(k, t)] = float(p)
    return out


def idx_at(panel, k, t):
    ts = [x for (kk, x) in panel if kk == k and x <= t[:5]]
    if ts:
        return panel[(k, max(ts))]
    ts = [x for (kk, x) in panel if kk == "SH" and x <= t[:5]]
    return panel[("SH", max(ts))] if ts else 0.0


def main():
    ds = R.days(X.START, X.END)
    day_i = {d: i for i, d in enumerate(ds)}
    events = []
    for l in EV.open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in day_i:
            events.append(e)
    events.sort(key=lambda e: (e["D"], e["t"]))
    print("events", len(events), flush=True)

    # 每日指数面板缓存 + 分钟数据预加载（R.mn 按日缓存，必须先装当天所有事件+前一日持仓）
    panels = {d: panel_index(d) for d in ds}
    prev = set()
    for d in ds:
        cur = {sym(e["code"]) for e in events if e["D"] == d}
        R.mn(d, cur | prev)
        prev = cur
    rows = []
    for e in events:
        d, c, t, px = e["D"], e["code"], e["t"], float(e["px"])
        row = R.dr(d).get(sym(c)) or {}
        try:
            pc = float(row["preClose"])
            pct = (px / pc - 1) * 100
            lim = limit_pct(c, e.get("name") or "")
            lp = pc * (1 + lim / 100)
            to_up = (px / lp - 1) * 100
        except (KeyError, TypeError, ValueError):
            continue
        prev_days = ds[max(0, day_i[d] - 5):day_i[d]]
        a5 = amp5(d, c, prev_days)
        bars = R.mn(d, {sym(c)}).get(sym(c)) or {}
        pos = pos_frac(bars, t, px)
        k = board_index(c)
        ip = idx_at(panels[d], k, t)
        rel = pct - ip
        dyn = pct / max(a5, 0.3)
        # 标签：T+1 开盘缺口
        i = day_i[d]
        label = None
        if i + 1 < len(ds):
            nrow = R.dr(ds[i + 1]).get(sym(c)) or {}
            try:
                gap = (float(nrow["open"]) / px - 1) * 100
                label = 1 if gap > LABEL_GAP else 0
            except (KeyError, TypeError, ValueError):
                label = None
        rows.append({**e, "pct": pct, "to_up": to_up, "rel": rel, "dyn": dyn, "pos": pos,
                     "idx": ip, "label": label, "key": (d, c, t, e["sig"])})
    print("rows with features", len(rows), "labels", sum(1 for r in rows if r["label"] is not None), flush=True)

    # walk-forward logistic
    feats = ["rel", "dyn", "pos", "idx", "to_up"]
    model = {}
    gate = {}
    pass_rate = {}
    days_sorted = sorted({r["D"] for r in rows})
    for d in days_sorted:
        train = [r for r in rows if r["D"] < d and r["label"] is not None and all(math.isfinite(r[f]) for f in feats)]
        cur = [r for r in rows if r["D"] == d and all(math.isfinite(r[f]) for f in feats)]
        if len(train) < 30 or not cur:
            for r in cur:
                gate[r["key"]] = True
            pass_rate[d] = (len(cur), len(cur))
            continue
        mu = [st.fmean([r[f] for r in train]) for f in feats]
        sd = [max(st.pstdev([r[f] for r in train]), 1e-9) for f in feats]
        Xs = [[(r[f] - mu[j]) / sd[j] for j, f in enumerate(feats)] for r in train]
        ys = [r["label"] for r in train]
        w = [0.0] * len(feats)
        b = 0.0
        lr, l2, iters = 0.08, 0.01, 200
        for _ in range(iters):
            gw = [0.0] * len(feats)
            gb = 0.0
            for xi, yi in zip(Xs, ys):
                z = b + sum(wj * xj for wj, xj in zip(w, xi))
                p = 1 / (1 + math.exp(-max(-30, min(30, z))))
                g = p - yi
                gb += g
                for j in range(len(w)):
                    gw[j] += g * xi[j]
            n = len(Xs)
            for j in range(len(w)):
                w[j] -= lr * (gw[j] / n + l2 * w[j])
            b -= lr * gb / n
        model[d] = {"mu": mu, "sd": sd, "w": w, "b": b, "n_train": len(train),
                    "train_pos": sum(ys) / len(ys)}
        passed = 0
        for r in cur:
            z = b + sum(wj * (r[f] - mu[j]) / sd[j] for j, (wj, f) in enumerate(zip(w, feats)))
            p = 1 / (1 + math.exp(-max(-30, min(30, z))))
            r["p"] = p
            gate[r["key"]] = p >= 0.5
            passed += p >= 0.5
        pass_rate[d] = (len(cur), passed)
    print("gate coverage", len(gate), "pass", sum(1 for v in gate.values() if v), "/", len(gate), flush=True)
    print("pass by day", {d: pass_rate[d] for d in days_sorted[:6]}, "...", {d: pass_rate[d] for d in days_sorted[-3:]}, flush=True)
    if model:
        last = days_sorted[-1]
        print("last model", last, json.dumps(model.get(last), ensure_ascii=False), flush=True)

    # 回测：无闸 vs 有闸，固定档第1张，卖截止=买档前1分钟
    ev_by_day = {d: [] for d in ds}
    for r in rows:
        ev_by_day[r["D"]].append(r)
    # 复用原始事件（X.sim 需要 D/t/available_t/code/name/sig/px/new/source）
    R._EVENTS.update({d: [e for e in events if e["D"] == d] for d in ds})
    prev = set()
    for d in ds:
        cur = {x["code"] for x in R._EVENTS[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur

    def gate_pred(d, e):
        return gate.get((d, e["code"], e["t"], e["sig"]), True)

    results = []
    for width in (1, 2, 3, 4, 5):
        starts = [a for a, _ in X.session_buckets(width) if "09:31" <= a <= "09:55"]
        for pref in starts:
            sell_end = f"{int(pref[:2]):02d}:{int(pref[3:5]) - 1:02d}" if int(pref[3:5]) > 0 else f"{int(pref[:2]) - 1:02d}:59"
            X.FIXED_SELL_END = sell_end
            for label, pred in (("base", None), ("gate", gate_pred)):
                res = X.sim(ds, width, pref, 1, "15:00", predicate=pred)
                stt = X.stats(res, len(ds))
                results.append({"width": width, "preferred": pref, "sell_end": sell_end,
                                "kind": label, **stt})
    # 保存
    OUT.with_suffix(".json").write_text(json.dumps({
        "label_gap": LABEL_GAP, "features": feats,
        "gate_pass": {"n": len(gate), "passed": sum(1 for v in gate.values() if v)},
        "pass_by_day": pass_rate, "last_model": model.get(days_sorted[-1]) if model else None,
        "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")

    # 每个宽度/时间：base vs gate 对比
    import collections
    print("\n=== 09:41 档 base vs gate ===")
    for x in results:
        if x["width"] == 1 and x["preferred"] == "09:41":
            print(x["kind"], "n", x["n"], "win %.1f" % x["win"], "avg %+.2f" % x["avg"],
                  "mult %.3f" % x["mult"], "daily %+.2f" % x["daily_pct"],
                  "early %+.2f/late %+.2f" % (x["early"]["avg"], x["late"]["avg"]),
                  "worst %+.2f" % x["worst"], "idle", x["no_signal_days"])
    # 最佳 gate（n>=20，按全期倍数）
    g = [x for x in results if x["kind"] == "gate" and x["n"] >= 20]
    b = max(g, key=lambda x: (x["mult"], x["win"]))
    print("\nBEST_GATE", json.dumps(b, ensure_ascii=False))
    # 每个宽度最佳 gate
    print("\n=== 每个宽度最佳 gate ===")
    for wd in (1, 2, 3, 4, 5):
        sub = [x for x in g if x["width"] == wd]
        if sub:
            x = max(sub, key=lambda x: x["mult"])
            print(f"m={wd} {x['preferred']} 卖{x['sell_end']} n={x['n']} 胜{x['win']:.1f}% 均{x['avg']:+.2f}% "
                  f"倍{x['mult']:.3f} 日均{x['daily_pct']:+.2f}% 前{x['early']['avg']:+.2f}/后{x['late']['avg']:+.2f} 最差{x['worst']:+.2f}% 空仓{x['no_signal_days']}")

    # 出图：slot comparison + best gated trade table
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
    for kind, col, lab in (("base", "#546e7a", "无闸"), ("gate", "#ffd54f", "市况闸")):
        sub = sorted([x for x in results if x["kind"] == kind and x["width"] == b["width"]],
                     key=lambda x: x["preferred"])
        ax.plot([x["preferred"] for x in sub], [x["mult"] for x in sub], color=col, lw=2, label=lab)
    ax.axhline(1.0, color="#ef5350", ls="--", lw=0.8)
    ax.set_title(f"{b['width']}分钟固定档：无闸 vs 市况闸（T+1卖到档前1分钟）", color="#e0e0e0", fontsize=12)
    ax.set_ylabel("期末倍数", color="#bdbdbd")
    ax.legend(facecolor="#0e1117", edgecolor="#37474f", labelcolor="#e0e0e0")
    fig.tight_layout()
    slot_png = ROOT / "results/live/buy_gate_slots_20261203.png"
    fig.savefig(slot_png, dpi=130, facecolor="#0e1117")
    print("WROTE", slot_png)
    print("WROTE", OUT.with_suffix(".json"))


if __name__ == "__main__":
    main()
