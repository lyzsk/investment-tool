# -*- coding: utf-8 -*-
"""sentiment_gate_backtest_20261203.py — 情绪阶段 + RS 买入闸（as-of，10/26-12/02）。

情绪阶段（用 T-1 收盘 md/2026S4/<D>.md 的财联社涨停池行）：
  冰点: 涨停<=30 且 跌停>=20 且 最高板<=3        -> 允许低吸
  高潮: 涨停>=80 且 封板率>=70 且 最高板>=5       -> 不买/减仓
  退潮: (跌停>涨停 或 封板率<=55) 且 涨停<60 且 最高板<=4 -> 不买
  其他: 中性 -> 允许
RS: 个股 pct - 其板块指数 pct >= 0（参照思维；弱市只做逆势强）。
卖：T+1 卖到买档前1分钟；买：1-5分钟固定档第1张，全天顺延。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402

R = X.R
OUT = ROOT / "results/live/sentiment_gate_20261203"
PAT = re.compile(r"财联社涨停池.*?涨停\s*(\d+)\s*只.*?炸板\s*(\d+).*?跌停\s*(\d+).*?封板率\s*(\d+)%.*?最高\s*(\d+)\s*天\s*(\d+)\s*板")


def md_stats(d):
    p = ROOT / "md/2026S4" / f"{d}.md"
    if not p.exists():
        return None
    for l in p.open(encoding="utf-8", errors="replace"):
        m = PAT.search(l)
        if m:
            zt, zb, dt, seal, maxd, maxb = map(int, m.groups())
            return {"zt": zt, "zb": zb, "dt": dt, "seal": seal, "maxd": maxd, "maxb": maxb}
    return None


def stage_of(s):
    if not s:
        return "中性"
    zt, dt, seal, maxb = s["zt"], s["dt"], s["seal"], s["maxb"]
    if zt <= 30 and dt >= 20 and maxb <= 3:
        return "冰点"
    if zt >= 80 and seal >= 70 and maxb >= 5:
        return "高潮"
    if (dt > zt or seal <= 55) and zt < 60 and maxb <= 4:
        return "退潮"
    return "中性"


def sym(c):
    return ("sh" if str(c)[0] in "659" else "sz") + str(c)


def board_index(c):
    c = str(c)
    if c.startswith(("300", "301")):
        return "CYB"
    if c.startswith(("688", "689")):
        return "KC50"
    if c.startswith(("8", "4")):
        return "GZ2000"
    if c.startswith("6"):
        return "SH"
    return "SZ"


def panel(d):
    out = {}
    p = ROOT / "downloads/market" / d / "panel_minute.jsonl"
    if p.exists():
        for l in p.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            k, t, pc = r.get("k"), (r.get("t") or "")[:5], r.get("pct")
            if k and t and pc is not None:
                out.setdefault(k, {})[t] = float(pc)
    return out


def idx_at(pan, k, t):
    m = pan.get(k) or {}
    ts = [x for x in m if x <= t[:5]]
    if ts:
        return m[max(ts)]
    m = pan.get("SH") or {}
    ts = [x for x in m if x <= t[:5]]
    return m[max(ts)] if ts else 0.0


def main():
    ds = R.days(X.START, X.END)
    all_days = sorted(p.name for p in (ROOT / "downloads/market").glob("2026-*")
                      if (p / "kline_day.jsonl").exists() and p.name <= X.END)
    events = []
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in ds:
            events.append(e)
    stages, stats = {}, {}
    for d in ds:
        i = all_days.index(d) if d in all_days else -1
        prev = all_days[i - 1] if i > 0 else None
        s = md_stats(prev) if prev else None
        st = stage_of(s)
        stages[d] = st
        stats[d] = {"prev": prev, **(s or {}), "stage": st}
    from collections import Counter
    print("stage days", Counter(stages.values()), flush=True)
    for d in ds:
        print(d, stages[d], stats[d].get("prev"), stats[d].get("zt"), stats[d].get("dt"), stats[d].get("seal"), stats[d].get("maxb"), flush=True)

    panels = {d: panel(d) for d in ds}
    rows = []
    for e in events:
        d, c, t = e["D"], e["code"], e["t"]
        row = R.dr(d).get(sym(c)) or {}
        try:
            pct = (float(e["px"]) / float(row["preClose"]) - 1) * 100
        except (KeyError, TypeError, ValueError):
            pct = 0.0
        ip = idx_at(panels[d], board_index(c), t)
        rows.append({**e, "pct": pct, "idx": ip, "rel": pct - ip})
    print("rows", len(rows), "rel>=0", sum(1 for r in rows if r["rel"] >= 0), flush=True)

    R._EVENTS.update({d: [e for e in events if e["D"] == d] for d in ds})
    prev = set()
    for d in ds:
        cur = {x["code"] for x in R._EVENTS[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur
    rmap = {(r["D"], r["code"], r["t"], r["sig"]): r for r in rows}

    def pred(d, e):
        r = rmap.get((d, e["code"], e["t"], e["sig"]))
        if r is None:
            return True
        return stages.get(d) not in ("退潮", "高潮") and r["rel"] >= 0

    results = []
    for width in (1, 2, 3, 4, 5):
        for pref, _ in X.session_buckets(width):
            if not ("09:31" <= pref <= "09:55"):
                continue
            sell_end = f"{int(pref[:2]):02d}:{int(pref[3:5]) - 1:02d}" if int(pref[3:5]) > 0 else f"{int(pref[:2]) - 1:02d}:59"
            X.FIXED_SELL_END = sell_end
            for label, p in (("base", None), ("stage_rs", pred)):
                res = X.sim(ds, width, pref, 1, "15:00", predicate=p)
                results.append({"width": width, "preferred": pref, "sell_end": sell_end,
                                "kind": label, **X.stats(res, len(ds))})
    OUT.with_suffix(".json").write_text(json.dumps({"stages": stages, "stats": stats,
        "results": results}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    print("\n=== 09:41 base vs stage_rs ===")
    for x in results:
        if x["width"] == 1 and x["preferred"] == "09:41":
            print(x["kind"], "n", x["n"], "win %.1f" % x["win"], "avg %+.2f" % x["avg"],
                  "mult %.3f" % x["mult"], "daily %+.2f" % x["daily_pct"],
                  "early %+.2f/late %+.2f" % (x["early"]["avg"], x["late"]["avg"]),
                  "worst %+.2f" % x["worst"], "idle", x["no_signal_days"])
    sres = [x for x in results if x["kind"] == "stage_rs" and x["n"] >= 20]
    b = max(sres, key=lambda x: (x["mult"], x["win"])) if sres else None
    print("\nBEST_STAGE_RS", json.dumps(b, ensure_ascii=False) if b else None)
    print("\n=== 每个宽度最佳 stage_rs ===")
    for wd in (1, 2, 3, 4, 5):
        sub = [x for x in sres if x["width"] == wd]
        if sub:
            x = max(sub, key=lambda x: x["mult"])
            print(f"m={wd} {x['preferred']} 卖{x['sell_end']} n={x['n']} 胜{x['win']:.1f}% 均{x['avg']:+.2f}% "
                  f"倍{x['mult']:.3f} 日均{x['daily_pct']:+.2f}% 前{x['early']['avg']:+.2f}/后{x['late']['avg']:+.2f} 最差{x['worst']:+.2f}% 空仓{x['no_signal_days']}")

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
    for kind, col, lab in (("base", "#546e7a", "无闸"), ("stage_rs", "#ffd54f", "情绪阶段+RS")):
        sub = sorted([x for x in results if x["kind"] == kind and x["width"] == 1], key=lambda x: x["preferred"])
        ax.plot([x["preferred"] for x in sub], [x["mult"] for x in sub], color=col, lw=2, label=lab)
    ax.axhline(1.0, color="#ef5350", ls="--", lw=0.8)
    ax.set_title("1分钟固定档：无闸 vs 情绪阶段+RS（T+1卖到档前1分钟）", color="#e0e0e0", fontsize=12)
    ax.set_ylabel("期末倍数", color="#bdbdbd")
    ax.legend(facecolor="#0e1117", edgecolor="#37474f", labelcolor="#e0e0e0")
    fig.tight_layout()
    png = ROOT / "results/live/sentiment_gate_slots_20261203.png"
    fig.savefig(png, dpi=130, facecolor="#0e1117")
    print("WROTE", png)
    print("WROTE", OUT.with_suffix(".json"))


if __name__ == "__main__":
    main()
