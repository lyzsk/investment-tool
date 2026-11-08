# -*- coding: utf-8 -*-
"""grade_replay_fast.py — 全量重放 a/b/c，验证新权重下 a 组是否优于 c 组（零 token）

不走 signal_context.build（太慢），用快速 ctx：
  board / theme_role 从当日 mood.jsonl（按 t as-of，每天缓存）
  regime 从 regime_state.json
  char 从日线近 60 日触板/封板
  gap / water_band 从日线 + pct
缺 market_green（设为 None，不参与加权）。
口径：T+1 开盘 / 全天最高 / 收盘，相对信号价。
跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/grade_replay_fast.py
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
DAILY = ROOT / "downloads" / "quotes" / "daily"
MKT = ROOT / "downloads" / "market"
LIVE = ROOT / "results" / "_live"
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
import signal_context as SC  # noqa: E402
import signal_grade as SG  # noqa: E402

_BARS, _MOOD = {}, {}


def bars(code):
    if code in _BARS:
        return _BARS[code]
    f = DAILY / f"{code}.json"
    if not f.exists():
        _BARS[code] = None
        return None
    try:
        j = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _BARS[code] = None
        return None
    _BARS[code] = {x["d"]: x for x in j.get("klines", []) if x.get("d") and x.get("c")}
    return _BARS[code]


def mood(D):
    if D in _MOOD:
        return _MOOD[D]
    rows = []
    f = MKT / D / "mood.jsonl"
    if f.exists():
        for l in f.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(l))
            except ValueError:
                continue
    _MOOD[D] = rows
    return rows


def limit_pct(code):
    c = str(code)
    return 20 if c.startswith(("300", "301", "688", "689")) else 30 if c.startswith(("8", "4", "92")) else 10


def prev_close(b, D):
    ds = sorted(k for k in b if k < D)
    return float(b[ds[-1]]["c"]) if ds else None


def board_before(b, D):
    ds = sorted(k for k in b if k < D)
    n = 0
    for i in range(len(ds) - 1, 0, -1):
        try:
            if float(b[ds[i]]["c"]) / float(b[ds[i - 1]]["c"]) - 1 >= 0.095:
                n += 1
            else:
                break
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            break
    return n


def char_fast(b, D):
    ds = sorted(k for k in b if k < D)[-61:]
    ev = sealed = broken = 0
    for i in range(1, len(ds)):
        try:
            c1, c0, h = float(b[ds[i]]["c"]), float(b[ds[i - 1]]["c"]), float(b[ds[i]]["h"])
        except (KeyError, TypeError, ValueError):
            continue
        if c0 <= 0:
            continue
        if c1 / c0 - 1 >= 0.095:
            ev += 1
            sealed += 1
        elif h / c0 - 1 >= 0.095:
            ev += 1
            broken += 1
    if ev == 0:
        return "未知"
    rate = sealed / ev
    if broken >= 4 and rate < 0.5:
        return "炸板多"
    if ev >= 8 and rate >= 0.5:
        return "妖/活跃"
    return "普通"


def ctx_fast(D, code, t, px, b, pv, lim):
    rows = [r for r in mood(D) if str(r.get("t") or "")[:8] <= str(t)[:8]]
    m = rows[-1] if rows else {}
    up = next((x for x in m.get("up") or [] if str(x[0]) == code), None)
    board = int(up[2]) if up and len(up) > 2 else 0
    cnt = Counter()
    for x in m.get("up") or []:
        if len(x) > 3:
            for th in str(x[3] or "").split("+"):
                th = th.strip()
                if th:
                    cnt[th] += 1
    ths = [x.strip() for x in str(up[3] or "").split("+") if x.strip()] if up and len(up) > 3 else []
    role = "无题材"
    if ths and cnt:
        role = "主线" if max(cnt.get(x, 0) for x in ths) >= max(cnt.values()) else "支线"
    prev_day = SC.prev_trade_day(D)
    reg = SC._regime_of(prev_day) if prev_day else {}
    gap = (float(b[D]["o"]) / pv - 1) * 100 if D in b else None
    pct = (float(px) / pv - 1) * 100
    wb, wpos = SC.water_band(pct, lim)
    wl = SC.water_level(pct, lim)
    try:
        import stock_type as ST
        st = ST.classify(code, D)["type"]
    except Exception:   # noqa: BLE001
        st = "未知"
    return {"D": D, "code": code, "t": t, "px": px, "pct": pct,
            "time_slot": SC._slot(t), "gap_pct": gap, "board": board,
            "theme_role": role, "theme_role_prev": "无题材", "theme_board_prev": None,
            "theme_phase": "无题材", "theme_name": "",
            "limit_pct": lim, "is_cb": str(code)[:2] in ("11", "12"),
            "stock_char": char_fast(b, D), "stock_type": st, "market_now": "",
            "water_band": wb, "water_level": wl, "water_pos": wpos,
            **reg}


def agg(rs):
    """主口径：T+1 最高 vs 买入价（用户 11/7 令，收盘只作参考）"""
    if not rs:
        return None
    return {"n": len(rs),
            "o": round(median(r["ro"] for r in rs), 2),
            "h": round(median(r["rh"] for r in rs), 2),
            "c": round(median(r["rc"] for r in rs), 2),
            "wh": round(sum(1 for r in rs if r["rh"] > 0) / len(rs) * 100, 1),
            "wh2": round(sum(1 for r in rs if r["rh"] >= 2) / len(rs) * 100, 1),
            "wc": round(sum(1 for r in rs if r["rc"] > 0) / len(rs) * 100, 1)}


def main():
    rows, skipped = [], 0
    for f in sorted(LIVE.glob("*/signals.jsonl")):
        D = f.parent.name
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            code, px, t, pct = e.get("code"), e.get("px"), e.get("t"), e.get("pct")
            if not code or not px or not t:
                continue
            b = bars(code)
            if not b or D not in b:
                skipped += 1
                continue
            ds = sorted(k for k in b if k > D)
            if not ds:
                skipped += 1
                continue
            d1 = b[ds[0]]
            pv = prev_close(b, D)
            if not pv:
                skipped += 1
                continue
            lim = limit_pct(code)
            try:
                ctx = ctx_fast(D, code, t, px, b, pv, lim)
                base = {"sig": e.get("sig"),
                        "ro": (float(d1["o"]) / float(px) - 1) * 100,
                        "rh": (float(d1["h"]) / float(px) - 1) * 100,
                        "rc": (float(d1["c"]) / float(px) - 1) * 100}
                if e.get("sig") == "S4a":   # 11/8: 同一炸板, 空仓(dip)/持仓(hold)各判一次
                    for mode, hold in (("dip", False), ("hold", True)):
                        e2 = dict(e)
                        e2["hold"] = hold
                        rows.append({**base, "mode": mode, "g": SG.grade(e2, ctx)["grade"]})
                else:
                    e2 = dict(e)
                    e2["hold"] = False
                    rows.append({**base, "mode": "", "g": SG.grade(e2, ctx)["grade"]})
            except Exception:   # noqa: BLE001
                skipped += 1

    print(f"样本 {len(rows)} · 跳过 {skipped}")
    grp = defaultdict(list)
    for r in rows:
        key = ("S4a_" + r["mode"]) if r.get("mode") else r["sig"]
        grp[(key, r["g"])].append(r)

    print("\n信号      级  n    开盘    最高    收盘   高胜%  +2%率  收胜%")
    bad = []
    for sig in sorted({("S4a_" + r["mode"]) if r.get("mode") else r["sig"] for r in rows}, key=str):
        d = {}
        for g in ("a", "b", "c"):
            z = agg(grp.get((sig, g)) or [])
            if z:
                d[g] = z
                print(f"{sig:9s} {g} {z['n']:4d} {z['o']:+7.2f} {z['h']:+7.2f} {z['c']:+7.2f} {z['wh']:6.1f} {z['wh2']:6.1f} {z['wc']:6.1f}")
        if "a" in d and "c" in d and d["a"]["n"] >= 5 and d["c"]["n"] >= 5:
            if d["a"]["h"] <= d["c"]["h"]:
                bad.append((sig, d["a"]["h"], d["c"]["h"], d["a"]["n"], d["c"]["n"]))
        print()

    print("== a 组 T+1 最高中位 <= c 组（按用户口径无区分度）")
    for x in bad:
        print("  ", x)


if __name__ == "__main__":
    main()
