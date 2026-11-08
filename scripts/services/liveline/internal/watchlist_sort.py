# -*- coding: utf-8 -*-
"""watchlist_sort.py — 自选整理建议（2026-11-05 用户令；零 token，只读本地数据）

用途：每天收盘后（check md 总结微信里）给一句“自选怎么摆”的机械建议：
  - 主题组按当日热度排序（当日涨停只数 + 组内平均涨幅），置顶最热的两组；
  - 组内个股按当日涨幅排前 / 排后；
  - 热点大簇里今天新涨停、但自选里没有的票 → 可加观察（最多 5 只）；
  - 冷簇 + 当日大跌 → 可降级到观察。

数据：scripts/services/liveline/internal/watchlist_user.json（分组）；downloads/market/<日>/kline_day.jsonl（涨跌幅）；
      downloads/market/<日>/mood.jsonl（大盘情绪，可选）；scripts/ontology/knowledge/theme_tree（大簇/子簇 + 当日涨停）。

用法：python scripts/services/liveline/internal/watchlist_sort.py --date 2026-11-05
      python scripts/services/liveline/internal/watchlist_sort.py --test
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
WL = ROOT / "scripts" / "services" / "liveline" / "internal" / "watchlist_user.json"
MKT = ROOT / "downloads" / "market"
sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))

FIXED_GROUPS = {"转债", "今日操作", "宏观"}   # 不按题材热度排，按各自逻辑展示


def _pct_map(day):
    p = MKT / day / "kline_day.jsonl"
    out = {}
    if not p.exists():
        return out
    for line in p.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        pre, close = r.get("preClose"), r.get("close")
        if pre and close:
            out[str(r.get("code") or str(r.get("symbol", ""))[2:])] = (close / pre - 1) * 100
    return out


def _mood(day):
    p = MKT / day / "mood.jsonl"
    if not p.exists():
        return {}
    last = None
    for line in p.open(encoding="utf-8"):
        try:
            last = json.loads(line)
        except ValueError:
            pass
    return last or {}


def _group_cluster(name, tree_clusters):
    """组名 → 大簇（精确 canonical 优先，其次互相包含，如 "PCB/半导体" → 半导体）。"""
    import theme_tree as TT
    c = TT.canonical(name)
    if c in tree_clusters:
        return c
    for cl in tree_clusters:
        if cl in name or name in cl:
            return cl
    return None


def suggest(day):
    import theme_tree as TT
    if not WL.exists():
        return {}
    wl = json.loads(WL.read_text(encoding="utf-8"))
    groups = wl.get("groups") or {}
    pct = _pct_map(day)
    mood = _mood(day)
    data = TT.load()
    tree_clusters = {c["cluster"] for c in data["tree"]}
    zt = data.get("recent") or []
    zt = [r for r in zt if r.get("date") == day] or zt
    heat = {}
    for r in zt:
        heat[r["cluster"]] = heat.get(r["cluster"], 0) + 1
    top_clusters = [c for c, _ in sorted(heat.items(), key=lambda kv: -kv[1])]

    # 自选里已有的代码
    held = {code for rows in groups.values() for code, _ in rows}
    rows_out = []
    for gname, rows in groups.items():
        cl = _group_cluster(gname, tree_clusters)
        vals = [pct.get(code) for code, _ in rows if pct.get(code) is not None]
        avg = sum(vals) / len(vals) if vals else None
        stocks = []
        for code, name in rows:
            p = pct.get(code)
            if p is None:
                continue
            info = TT.of(code, day)
            stocks.append({"code": code, "name": name, "pct": round(p, 2),
                           "cluster": info.get("cluster"), "sub": info.get("sub"),
                           "hot": info.get("cluster") in top_clusters[:3]})
        stocks.sort(key=lambda x: -x["pct"])
        rows_out.append({"group": gname, "cluster": cl, "heat": heat.get(cl, 0) if cl else 0,
                         "avg": round(avg, 2) if avg is not None else None,
                         "fixed": gname in FIXED_GROUPS, "n": len(rows),
                         "top": stocks[:3], "bottom": stocks[-2:] if len(stocks) > 3 else []})
    theme_groups = [g for g in rows_out if not g["fixed"]]
    theme_groups.sort(key=lambda g: (-(g["heat"] or 0), -(g["avg"] if g["avg"] is not None else -99)))
    fixed_groups = [g for g in rows_out if g["fixed"]]
    fixed_groups.sort(key=lambda g: -len(g["top"]))

    adds = []
    for c in top_clusters[:3]:      # 每个热点大簇最多 2 只，避免清一色同一题材
        n_c = 0
        for r in zt:
            if len(adds) >= 5 or n_c >= 2:
                break
            if r["cluster"] == c and r["code"] not in held and all(a["code"] != r["code"] for a in adds):
                adds.append({"code": r["code"], "name": r["name"], "cluster": c,
                             "board": r.get("board"), "time": r.get("time")})
                n_c += 1
    drops = [s for g in theme_groups for s in g["bottom"]
             if s["pct"] <= -3 and not s["hot"]]
    drops.sort(key=lambda x: x["pct"])
    return {"day": day, "mood": {"avg": mood.get("avg"), "zt": mood.get("zt"),
                                 "rise": mood.get("rise"), "fall": mood.get("fall")},
            "heat": heat, "top_clusters": top_clusters[:5],
            "groups": theme_groups + fixed_groups, "adds": adds[:5], "drops": drops[:5],
            "n_watch": len(held), "n_zt": len(zt)}


def render(s):
    if not s:
        return ""
    d = s["day"][5:]
    hot = " ".join(f"{c}{s['heat'][c]}" for c in s["top_clusters"][:3] if s["heat"].get(c))
    m = s["mood"]
    L = [f"自选整理 {d}（机械排序，非买卖建议）"]
    if m.get("zt") is not None:
        L.append(f"市场: 涨停 {m.get('zt')} / 上涨 {m.get('rise')} 下跌 {m.get('fall')} / 均 {m.get('avg')}%")
    if hot:
        L.append(f"热点大簇: {hot}")
    tg = [g for g in s["groups"] if not g["fixed"]]
    if tg:
        pin = " > ".join(f"{g['group']}(涨停{g['heat']}·均{g['avg']:+.1f}%)" if g["avg"] is not None
                         else f"{g['group']}(涨停{g['heat']})" for g in tg[:2])
        L.append(f"置顶组: {pin}")
        for g in tg[:3]:
            names = "、".join(f"{x['name']}{x['pct']:+.1f}" for x in g["top"][:3])
            if names:
                L.append(f"  {g['group']}: {names}")
    fg = [g for g in s["groups"] if g["fixed"]]
    for g in fg:
        names = "、".join(f"{x['name']}{x['pct']:+.1f}" for x in g["top"][:3])
        if names:
            L.append(f"{g['group']}: {names}")
    if s["adds"]:
        L.append("可加观察: " + "、".join(f"{a['name']}({a['cluster']},{a.get('board') or ''})" for a in s["adds"]))
    if s["drops"]:
        L.append("可降级: " + "、".join(f"{x['name']}{x['pct']:+.1f}" for x in s["drops"]))
    L.append(f"[置信 中 · 样本: 自选{s['n_watch']}只/当日涨停{s['n_zt']}只 · "
             f"失效条件: 题材一日游、行情缺数据、组名与大簇对不上]")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.test:
        s = suggest("2026-11-05")
        assert s and s["groups"], "没有分组"
        assert any(g["cluster"] for g in s["groups"]), "组名没映射到大簇"
        txt = render(s)
        assert "自选整理" in txt and "置信" in txt
        print(txt)
        print("\nWATCHLIST_SORT SELFTEST PASS")
        return
    day = a.date or sorted(p.name for p in MKT.glob("20??-??-??"))[-1]
    s = suggest(day)
    print(json.dumps(s, ensure_ascii=False, indent=1) if a.json else render(s))


if __name__ == "__main__":
    main()
