# -*- coding: utf-8 -*-
"""采集池/盯盘池 as-of 审计：真实买入候选，统一T+1固定09:41退出。
不拿导师腿收益冒充信号收益；不写线上规则。
"""
import collections
import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import signal_strategy_search as X  # noqa: E402
R = X.R
START, END = "2026-11-11", "2026-12-02"


def pool_states(d):
    picker, collect = [], []
    p = R.LIVE / d / "picker_changes.jsonl"
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                r = json.loads(l)
                picker.append((r.get("t") or "", set(r.get("st_in") or []), set(r.get("st_out") or [])))
            except ValueError:
                pass
    p = R.LIVE / d / "collect_pool_changes.jsonl"
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                r = json.loads(l)
                inn = {str(x)[-6:] for x in r.get("in") or []}
                out = {str(x)[-6:] for x in r.get("out") or []}
                collect.append((r.get("t") or "", inn, out))
            except ValueError:
                pass
    return picker, collect


def member_at(rows, code, t):
    cur = set()
    for ts, inn, out in rows:
        if ts > t:
            break
        cur = (cur | inn) - out
    return cur


def lhb(d):
    return R.S._lhb_prev_map(d)


def prev_amount_rank(d, end):
    ds = [x for x in R.all_days(end) if x < d]
    if not ds:
        return {}
    rows = []
    for s, r in R.dr(ds[-1]).items():
        c = s[2:]
        try:
            a = float(r.get("amount") or 0)
        except (TypeError, ValueError):
            continue
        if len(c) == 6 and c[0] in "036" and a > 0:
            rows.append((c, a))
    rows.sort(key=lambda x: -x[1])
    return {c: i / max(1, len(rows)-1) for i, (c, _) in enumerate(rows)}


def main():
    R.S.load_yaml()
    ds = R.days(START, END)
    grouped = {d: [] for d in R.days(X.START, X.END)}
    for l in (ROOT / "results/live/signal_strategy_events_20261203.jsonl").open(encoding="utf-8"):
        e = json.loads(l)
        if e.get("D") in grouped:
            grouped[e["D"]].append(e)
    R._EVENTS.update(grouped)
    # 分钟只保留当日/前日事件票，供买卖成交与T+1退出。
    prev = set()
    for d in grouped:
        cur = {x["code"] for x in grouped[d]}
        R.mn(d, {R.sym(c) for c in cur | prev})
        prev = cur
    nxt = {d: ds[i+1] if i+1 < len(ds) else None for i, d in enumerate(ds)}
    rows = []
    for d in ds:
        if not nxt[d]:
            continue
        pick_rows, coll_rows = pool_states(d)
        pb = R.prev_board(d, END)
        lm = lhb(d)
        ar = prev_amount_rank(d, END)
        tagsets = {k: R.tags(d, led) for k, led in {"liu": "liuyiqing", "zhi": "zhiyingjuexin", "qh": "lianghuaxiaohao", "zs": "zuoshoudeirong", "xj": "xingjianye"}.items()}
        seen = set()
        for e in R.events(d, END):
            c = e["code"]
            if c in seen:
                continue
            f, why = R.next_fill(d, e)
            if not f:
                continue
            try:
                sp = X.sell_plan(nxt[d], {"code": c, "buy_px": f["buy_px"], "sell_end": "09:41"})
            except RuntimeError:
                continue
            pc = float((R.dr(d).get(R.sym(c)) or {}).get("preClose") or 0)
            op = float((R.dr(d).get(R.sym(c)) or {}).get("open") or 0)
            ret = (sp["sell_px"] * (1-R.FEE) / (f["buy_px"] * (1+R.FEE)) - 1) * 100
            t = e["available_t"]
            pnow = member_at(pick_rows, c, t)
            p10 = member_at(pick_rows, c, R.add_seconds(t, -600))
            row = {"d": d, "t": t, "code": c, "name": e["name"], "sig": e["sig"], "new": e["new"],
                   "ret": ret, "pct": (e["px"]/pc-1)*100 if pc else None,
                   "gap": (op/pc-1)*100 if pc and op else None,
                   "board": pb.get(c, 0), "lhb_net": lm.get(c, 0), "amt_rank": ar.get(c),
                   "picker": int(c in pnow), "picker_recent10": int(c in pnow or c in p10),
                   "collect": int(c in member_at(coll_rows, c, t)),
                   "daily_fallback": sp.get("fallback", 0), "sell_why": sp["why"]}
            for k, ss in tagsets.items():
                row[k] = int(c in ss)
            row["mentor"] = int(any(row[k] for k in tagsets))
            rows.append(row)
            seen.add(c)
    out = ROOT / "results/live/pool_picker_audit_20261203.csv"
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)

    def agg(rs):
        v = [r["ret"] for r in rs]
        if not v:
            return {"n": 0}
        s = sorted(v)
        byday = collections.defaultdict(list)
        for r in rs:
            byday[r["d"]].append(r["ret"])
        daymeans = [statistics.fmean(x) for x in byday.values()]
        return {"n": len(v), "win": sum(x > 0 for x in v)/len(v)*100,
                "avg": statistics.fmean(v), "med": statistics.median(v),
                "p10": s[max(0, int(len(v)*.1))], "p90": s[min(len(v)-1, int(len(v)*.9))],
                "worst": s[0], "best": s[-1], "day_avg": statistics.fmean(daymeans)}
    groups = {
        "全部": lambda r: True,
        "采集池内": lambda r: r["collect"] == 1,
        "采集池外": lambda r: r["collect"] == 0,
        "Picker当前在内": lambda r: r["picker"] == 1,
        "Picker当前在外": lambda r: r["picker"] == 0,
        "Picker近10分钟曾在": lambda r: r["picker_recent10"] == 1,
        "导师标签": lambda r: r["mentor"] == 1,
        "昨板≥2": lambda r: r["board"] >= 2,
        "LHB净买": lambda r: r["lhb_net"] > 0,
        "导师标签且未触板(<9%)": lambda r: r["mentor"] == 1 and r["pct"] < 9,
        "Picker内且涨幅<5%": lambda r: r["picker"] == 1 and r["pct"] < 5,
        "Picker内且涨幅≥5%": lambda r: r["picker"] == 1 and r["pct"] >= 5,
        "Picker外但有导师标签": lambda r: r["picker"] == 0 and r["mentor"] == 1,
        "采集池内且导师标签": lambda r: r["collect"] == 1 and r["mentor"] == 1,
        "采集池内且昨板≥2": lambda r: r["collect"] == 1 and r["board"] >= 2,
        "LHB净买且有导师标签": lambda r: r["lhb_net"] > 0 and r["mentor"] == 1,
        "Picker或导师标签": lambda r: r["picker"] == 1 or r["mentor"] == 1,
        "Picker且导师标签": lambda r: r["picker"] == 1 and r["mentor"] == 1,
    }
    summary = {k: agg([r for r in rows if fn(r)]) for k, fn in groups.items()}
    md = ["# 采集池 / 盯盘池 as-of 审计 · 2026-12-03", "",
          f"> {START}~{END}；{len(rows)} 个买入候选（每票每日第一笔）；下一分钟成交；T+1固定09:30–09:41，-6%止损/+8%回落2%。", "",
          "| 分组 | n | 胜率% | 均% | 中位% | P10 | P90 | 最差 | 最好 | 日均(按日等权) |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in summary.items():
        if not v["n"]:
            continue
        md.append(f"| {k} | {v['n']} | {v['win']:.1f} | {v['avg']:+.2f} | {v['med']:+.2f} | {v['p10']:+.2f} | {v['p90']:+.2f} | {v['worst']:+.2f} | {v['best']:+.2f} | {v['day_avg']:+.2f} |")
    md += ["", "## 拆分窗口", "", "| 分组 | 11/11–11/24 n/均% | 11/25–12/02 n/均% |", "|---|---|---|"]
    for k, fn in groups.items():
        a = agg([r for r in rows if fn(r) and r["d"] <= "2026-11-24"])
        b = agg([r for r in rows if fn(r) and r["d"] > "2026-11-24"])
        md.append(f"| {k} | {a['n']}/{a.get('avg', 0):+.2f} | {b['n']}/{b.get('avg', 0):+.2f} |")
    md += ["", f"数据质量：日线兜底 {sum(r['daily_fallback'] for r in rows)} 笔；采集池/盯盘池按各自 changes 日志截至事件可见时刻重建。", ""]
    mdp = ROOT / "results/live/pool_picker_audit_20261203.md"
    mdp.write_text("\n".join(md), encoding="utf-8")
    print("ROWS", len(rows))
    for k, v in summary.items():
        if v["n"]:
            print(k, f"n{v['n']} 胜{v['win']:.0f}% 均{v['avg']:+.2f}% 中{v['med']:+.2f}%")
    print("WROTE", mdp)


if __name__ == "__main__":
    main()
