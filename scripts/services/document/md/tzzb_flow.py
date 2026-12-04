# -*- coding: utf-8 -*-
"""tzzb_flow.py — 选手当日操作提取（2026-11-10 凌晨；零 token）

数据：downloads/tzzb/<ledger>/change_bs_<code>_p1.json 的 change_list
方向：op=1 买入 / op=2 卖出；buy_sell 细分 1~4 买类、7~8 卖类
接口：today(D) -> {code: {name, buys:[{ledger,t,px,qty}], sells:[...]}}
      top_players(D) -> 全期/近20日/近5日三窗口 top 的 3~6 位选手
      flow_for(D, players) -> {code: {buy_n, sell_n, top_buy, top_sell, buy_players, sell_players}}
用法：python tzzb_flow.py --date 2026-11-09
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "lhb" / "internal"))
import mentor_overlap as MO  # 复用项目统一买卖方向口径，不重复定义


def today(D):
    out = {}
    for f in glob.glob(str(ROOT / "downloads" / "tzzb" / "*" / "change_bs_*.json")):
        ledger = os.path.basename(os.path.dirname(f))
        if ledger.startswith("_"):
            continue
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for r in (d.get("ex_data") or {}).get("change_list") or []:
            if D not in str(r.get("trans_date", "")):
                continue
            code = r.get("stock_code")
            if not code:
                continue
            side = "buy" if MO.norm_op(r) == "1" else "sell"
            row = out.setdefault(code, {"name": r.get("stock_name"), "buys": [], "sells": []})
            row[side + ("s" if side == "buy" else "s")].append({
                "ledger": ledger, "t": str(r.get("trans_date"))[11:19],
                "px": float(r.get("trans_price") or 0), "qty": int(r.get("trans_count") or 0),
            })
    return out


def top_players(D, top_n=8, min_players=3, fresh_days=10):
    """全期/近20日/近5日三窗口排名，取三窗口都进 top_n 的选手；不足 min_players 时放宽到 2/3 窗口。
    只读本地 nav_daily.json，零 token；返回 3~6 位，供自选卡同级 tie-breaker。
    口径（2026-11-11 用户批）：全时期 + 近20日 + 近5日 top；动态分层后 3~6 名选手。
    """
    names = {}
    sm = ROOT / "results" / "_live" / D / "selected_mentors.json"
    try:
        for r in (json.loads(sm.read_text(encoding="utf-8")).get("ranked") or []):
            if r.get("id"):
                names[str(r["id"])] = r.get("name") or str(r["id"])
    except (OSError, ValueError):
        pass
    try:
        cut = (dt.date.fromisoformat(D) - dt.timedelta(days=fresh_days)).strftime("%Y%m%d")
    except ValueError:
        cut = ""
    rows = []
    for f in glob.glob(str(ROOT / "downloads" / "tzzb" / "*" / "nav_daily.json")):
        ledger = os.path.basename(os.path.dirname(f))
        if ledger.startswith("_"):
            continue
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pts = {}
        for x in ((d.get("ex_data") or {}).get("index_list") or []):
            try:
                pts[str(x.get("date"))] = float(x.get("index"))
            except (TypeError, ValueError):
                continue
        pts = [(k, v) for k, v in sorted(pts.items()) if v > 0]
        if len(pts) < 6:
            continue
        last = pts[-1][0]
        if cut and last < cut:
            continue

        def ret(n):
            return (pts[-1][1] / pts[-n][1] - 1) * 100 if len(pts) >= n else None

        rows.append({"ledger": ledger, "name": names.get(ledger, ledger), "last": last,
                     "ret_all": ret(len(pts)), "ret20": ret(21), "ret5": ret(6)})
    if not rows:
        return []
    for key, rk in (("ret_all", "rank_all"), ("ret20", "rank_20"), ("ret5", "rank_5")):
        ranked = sorted([r for r in rows if r[key] is not None], key=lambda r: (-r[key], r["ledger"]))
        for i, r in enumerate(ranked, 1):
            r[rk] = i

    def top(r, k):
        return r.get(k, 999) <= top_n

    sel = [r for r in rows if all(top(r, k) for k in ("rank_all", "rank_20", "rank_5"))]
    how = "3窗口"
    if len(sel) < min_players:   # 三窗口交集太窄时放宽到 2/3 窗口，仍按平均名次取前 6
        sel = [r for r in rows if sum(top(r, k) for k in ("rank_all", "rank_20", "rank_5")) >= 2]
        how = "2/3窗口"
    for r in sel:
        ks = [r[k] for k in ("rank_all", "rank_20", "rank_5") if r.get(k) is not None]
        r["avg_rank"] = round(sum(ks) / len(ks), 2) if ks else 999
    sel.sort(key=lambda r: (r["avg_rank"], r["ledger"]))
    out, seen = [], set()
    for r in sel:
        key = re.sub(r"\s+", "", str(r["name"])).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({**r, "selected_by": how})
    return out[:6]


def flow_for(D, players, flow=None):
    """把 top 选手当日买卖腿聚到票上；players=top_players() 的返回。"""
    sel = {p["ledger"]: p["name"] for p in players or []}
    if not sel:
        return {}
    t = flow if flow is not None else today(D)
    out = {}
    for code, v in t.items():
        bs = [x for x in v.get("buys") or [] if x.get("ledger") in sel]
        ss = [x for x in v.get("sells") or [] if x.get("ledger") in sel]
        if not bs and not ss:
            continue
        bp = sorted({sel[x["ledger"]] for x in bs})
        sp = sorted({sel[x["ledger"]] for x in ss})
        out[code] = {"buy_n": len(bs), "sell_n": len(ss), "buy_players": bp, "sell_players": sp,
                     "top_buy": len(bp), "top_sell": len(sp), "net_n": len(bs) - len(ss)}
    return out


def summary(D, top=10):
    t = today(D)
    rows = []
    for code, v in t.items():
        nb, ns = len(v["buys"]), len(v["sells"])
        led = ",".join(sorted({x["ledger"] for x in v["buys"] + v["sells"]}))
        rows.append({"code": code, "name": v["name"], "buys": nb, "sells": ns, "ledgers": led})
    rows.sort(key=lambda x: -(x["buys"] + x["sells"]))
    return rows[:top]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    s = summary(a.date, 20)
    print(f"{a.date}: {len(today(a.date))} 只票有选手操作")
    for x in s:
        print(f"  {x['name']}({x['code']}) 买{x['buys']} 卖{x['sells']} | {x['ledgers']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
