# -*- coding: utf-8 -*-
"""theme_leader_fill_20261203.py — 空仓日"最强主线核心高标"补位（零 token）。

来源（11/06 股灾日桃哥复盘+刘忆青东方海洋）：弱市赚钱靠"当下最强主线的核心高标"，不是首板形态。
规则：主链（V3）全天无卡时，全仓买"近 3 日最强题材（涨停家数 top2）内、近 13 日涨停次数最多的票"，
      09:41–10:00 涨幅[-5%,+5%] 第一根分钟 open；T+1 09:30–09:40:59 卖。
对照：V3 不补位 / V3+首板 / V3+主线高标。
"""
import json
import statistics as ST
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/paperline/tools"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402
import theme_life as TLF  # noqa: E402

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

    rows = TLF.rows_canon()   # (date, theme, name, code, board, sealed, time, tags)
    by_date = {}
    for r in rows:
        by_date.setdefault(r[0], []).append(r)
    days = RP.day_dirs("2026-09-01", END)
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))

    def leader_pick(D, fresh=False):
        """fresh=True: 昨日新冒头题材(昨涨停≥3家 且 前一日≤1家)的高标；否则近3日最强题材 top2 的高标。"""
        i = days.index(D)
        recent = days[max(0, i - 3):i]
        if fresh:
            if len(recent) < 2:
                return None
            d_last, d_prev = recent[-1], recent[-2]
            cnt_last = Counter(r[1] for r in by_date.get(d_last, []) if r[5])
            cnt_prev = Counter(r[1] for r in by_date.get(d_prev, []) if r[5])
            tops = [th for th, n in cnt_last.items() if n >= 3 and cnt_prev.get(th, 0) <= 1]
        else:
            cnt = Counter()
            for pd in recent:
                for r in by_date.get(pd, []):
                    if r[5]:
                        cnt[r[1]] += 1
            tops = [th for th, _ in cnt.most_common(2)]
        if not tops:
            return None
        best = None
        for th in tops:
            for r in by_date.get(recent[-1], []):
                if r[1] != th:
                    continue
                c = str(r[3])
                if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                    continue
                n = 0
                for d0, rr in [(d0, rr) for d0, rr in hist.get(c, []) if d0 < D][-13:]:
                    lu = float(rr.get("limitUp") or 0)
                    if lu > 0 and float(rr.get("close") or 0) >= lu - 0.005:
                        n += 1
                if best is None or n > best[0]:
                    best = (n, c, th)
        return best

    def fill(D, fresh=False):
        best = leader_pick(D, fresh)
        if not best:
            return None
        n, c, th = best
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        pc = float((kd.get(c) or {}).get("preClose") or 0)
        if pc <= 0:
            return None
        bars = mn.get(c) or {}
        for hm in sorted(bars):
            if not ("09:41" <= hm <= "10:00"):
                continue
            pct = (float(bars[hm]["close"]) / pc - 1) * 100
            if -5.0 <= pct <= 5.0:
                return {"code": c, "buy": float(bars[hm]["open"]), "theme": th, "boards13": n, "hm": hm}
        return None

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
                fp = fill(D, fresh=(mode == "fresh"))
                if fp:
                    qty = int(cash / (fp["buy"] * 100)) * 100
                    if qty >= 100:
                        cash -= qty * fp["buy"] * (1 + R.FEE)
                        pos = {"kind": "fill", "code": fp["code"], "buy": fp["buy"], "qty": qty, "D": D,
                               "theme": fp["theme"], "b13": fp["boards13"]}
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
            print(f"   补 {r['D']} {r['code']} 主题{r.get('theme')} 13日板{r.get('b13')} buy{r['buy']:.2f} ret{r['ret']:+.1f}%", flush=True)
        return st

    base = run(None)
    ld = run("leader")
    fr = run("fresh")
    for nm, st_ in (("V3", base), ("V3+主线高标", ld), ("V3+新冒头高标", fr)):
        print(nm, json.dumps({k: v for k, v in st_.items() if k != "curve"}, ensure_ascii=False), flush=True)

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
    for nm, st_, col in (("V3不补位", base, "#ffd54f"), ("新冒头题材高标", fr, "#4fc3f7"), ("近3日最强题材高标", ld, "#ef5350")):
        cv = st_["curve"]
        ax.plot(range(len(cv)), [v for _, v in cv], lw=2, color=col, label=f"{nm} {cv[-1][1] / 100000:.3f}x")
    ax.axhline(100000, color="#ef5350", ls="--", lw=0.8)
    ax.set_xticks(range(len(ds)))
    ax.set_xticklabels([d[5:] for d in ds], rotation=60, fontsize=7)
    ax.set_title("空仓日补位：主线高标对比 · 10/26–12/03 · 起点10万（逐日收盘估值）", color="#e0e0e0", fontsize=13)
    ax.set_ylabel("资金", color="#bdbdbd")
    ax.legend(facecolor="#0e1117", edgecolor="#37474f", labelcolor="#e0e0e0")
    fig.tight_layout()
    out = ROOT / "results/live/theme_leader_curves_20261203.png"
    fig.savefig(out, dpi=130, facecolor="#0e1117")
    print("WROTE", out, flush=True)


if __name__ == "__main__":
    main()
