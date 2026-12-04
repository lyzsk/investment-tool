# -*- coding: utf-8 -*-
"""sizing_regime_v2_20261203.py — 仓位分层 + 市况二期 + 空仓日补位（零 token）。

主线 G2：旧信号+5导师 OR 题材家数≥3，09:41档第1张/顺延，全仓复利。
空仓日：市况映射的独立沉淀入场（09:42 分钟 open），按小仓位补位。
市况二期特征（09:41 as-of）：指数均值%、5分钟斜率（09:41 vs 09:36）、涨跌家数比、涨停数、封板率、
最高板（D-1 收盘的连续封板高度）。分档：高潮 / 冰点 / 退潮 / 强 / 中性。
映射：冰点=Spring 或(锤子且箱底)；退潮/高潮=不补；强=JOC 且题材热；中性=JOC 或((吞没|启明星)且题材热)。
仓位：主仓 100%；补位仓 frac（0/1/3、1/2、1）。卖出统一 T+1 09:30–09:40:59（-6%/+8%回落2%/截止）。
"""
import json
import sys
import statistics as ST
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402

END = "2026-12-03"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def load_hist():
    days = RP.day_dirs("2026-09-01", END)
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    return hist


def max_board(hist, D):
    mb = 0
    for series in hist.values():
        bars = [r for (d, r) in series if d < D][-10:]
        cnt = 0
        for r in reversed(bars):
            lu = float(r.get("limitUp") or 0)
            if lu > 0 and float(r.get("close") or 0) >= lu - 0.005:
                cnt += 1
            else:
                break
        mb = max(mb, cnt)
    return mb


def regime_v2(D, kd, mn, mb):
    # 指数 09:36 / 09:41
    p = RP.MKT / D / "index_snap.jsonl"
    last41, last36 = {}, {}
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            s, t = str(r.get("s")), str(r.get("t") or "")
            if s in ("sh000001", "sz399006", "sz399303") and t[:5] <= "09:41":
                last41[s] = (float(r.get("p") or 0), float(r.get("pc") or 0))
                if t[:5] <= "09:36":
                    last36[s] = float(r.get("p") or 0)
    idxp = [(v[0] / v[1] - 1) * 100 for v in last41.values() if v[0] > 0 and v[1] > 0]
    idx = ST.fmean(idxp) if idxp else 0.0
    sl = [(last41[s][0] / last36[s] - 1) * 100 for s in last41 if s in last36 and last36[s] > 0]
    slope = ST.fmean(sl) if sl else 0.0
    up = dn = zt = touched = 0
    for c, bars in mn.items():
        r = kd.get(c)
        if not r:
            continue
        try:
            pc = float(r.get("preClose") or 0)
            lu = float(r.get("limitUp") or 0)
        except (TypeError, ValueError):
            continue
        if pc <= 0:
            continue
        cls = [float(b["close"]) for hh, b in bars.items() if hh <= "09:41"]
        his = [float(b["high"]) for hh, b in bars.items() if hh <= "09:41"]
        if not cls:
            continue
        px = cls[-1]
        up += px > pc
        dn += px < pc
        if lu > 0:
            zt += px >= lu - 0.005
            touched += max(his or [0]) >= lu - 0.005
    br = up / max(1, up + dn)
    seal = zt / max(1, touched)
    if mb >= 5 and zt >= 12 and seal >= 0.7:
        lvl = "高潮"
    elif mb <= 3 and zt <= 15 and br < 0.45:
        lvl = "冰点"
    elif slope <= -0.3 and br < 0.5:
        lvl = "退潮"
    elif idx >= 0.25 and br >= 0.55 and slope >= -0.1:
        lvl = "强"
    else:
        lvl = "中性"
    return lvl, {"idx": round(idx, 2), "slope": round(slope, 2), "br": round(br, 2),
                 "zt": zt, "seal": round(seal, 2), "mb": mb}


def fill_ok(f, lvl):
    if lvl == "退潮" or lvl == "高潮":
        return False
    if lvl == "冰点":
        return f["spring"] or (f["hammer"] and f["pos"] <= 0.3)
    if lvl == "强":
        return f["joc"] and f["hot"]
    return f["joc"] or ((f["engulf"] or f["star"]) and f["hot"])


def main():
    X.END = END
    X.FIXED_SELL_END = "09:40"
    R.ALL_DAY_NEW = True
    R.NEW_END = "14:56:59"
    ds = R.days("2026-10-26", END)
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
    hist = load_hist()
    # ---- 主仓 G2 每日决策
    decisions = {}
    for d in ds:
        ev = X.bucketed(d, 1)
        pick = None
        for a, b in X.session_buckets(1):
            if a < "09:41" or a >= "15:00":
                continue
            xs = [e for e in ev[a] if e["new"] == 0 and
                  (e["code"] in tags[d] or (theme.get((d, e["code"], e["t"])) or 0) >= 3)]
            for e in xs:
                f, why = R.next_fill(d, e)
                if f:
                    pick = {"code": e["code"], "buy": f["buy_px"], "bar": f["buy_bar"], "sig": e["sig"]}
                    break
            if pick:
                break
        decisions[d] = pick
    # ---- 单遍：逐日市况 + 补位候选 + 4 个仓位档并行模拟
    FRACS = (0, 1 / 3, 0.5, 1.0)
    states = {f: {"cash": 100000.0, "pos": None, "rows": []} for f in FRACS}
    prev_d = None
    print("regime v2 表:", flush=True)
    for D in ds:
        kd = RP.load_day(D)
        mn = RP.load_minute(D)
        mb = max_board(hist, D)
        lvl, feat = regime_v2(D, kd, mn, mb)
        hot = RP.hot_theme_codes(prev_d) if prev_d else set()
        cands = {}
        for c in mn:
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            f = RP.feats(hist.get(c, []), D)
            if f:
                f["hot"] = c in hot
                cands[c] = f
        best = None
        for c, f in cands.items():
            if not fill_ok(f, lvl):
                continue
            sc = (2 * f["spring"] + 2 * f["joc"] + f["hammer"] + f["engulf"] + f["star"]
                  + f["hot"] + (f["lu60"] >= 2))
            if best is None or sc > best[0]:
                best = (sc, c)
        fill = None
        if best:
            sc, c = best
            ent = next((mn[c][hh] for hh in sorted(mn[c]) if hh >= "09:42"), None)
            if ent is not None:
                fill = {"code": c, "buy": float(ent["open"]), "sc": sc}
        d0 = decisions.get(D)
        print(f"  {D} {lvl} {feat} main={'Y' if d0 else '-'} fill={fill}", flush=True)
        for frac in FRACS:
            st_ = states[frac]
            if st_["pos"]:
                pos = st_["pos"]
                ex = RP.exit_with(mn, pos["code"], pos["buy"])
                if ex:
                    ret = (ex["sell"] * (1 - 0.0003) / (pos["buy"] * (1 + 0.0003)) - 1) * 100
                    st_["cash"] += pos["qty"] * ex["sell"] * (1 - 0.0003)
                    st_["rows"].append({**pos, **ex, "ret": ret, "sell_date": D})
                    st_["pos"] = None
            if d0:
                qty = int(st_["cash"] / (d0["buy"] * 100)) * 100
                if qty >= 100:
                    st_["cash"] -= qty * d0["buy"] * (1 + 0.0003)
                    st_["pos"] = {"kind": "main", "code": d0["code"], "buy": d0["buy"], "qty": qty}
            elif frac > 0 and fill:
                qty = int(st_["cash"] * frac / (fill["buy"] * 100)) * 100
                if qty >= 100:
                    st_["cash"] -= qty * fill["buy"] * (1 + 0.0003)
                    st_["pos"] = {"kind": "fill", "code": fill["code"], "buy": fill["buy"], "qty": qty}
        prev_d = D
    for frac in FRACS:
        st_ = states[frac]
        cash = st_["cash"]
        if st_["pos"]:
            pos = st_["pos"]
            close = float((R.dr(ds[-1]).get(R.sym(pos["code"])) or {}).get("close") or 0)
            if close > 0:
                cash += pos["qty"] * close
        mult = cash / 100000
        rows = st_["rows"]
        rets = [r["ret"] for r in rows]
        main = [r for r in rows if r["kind"] == "main"]
        fillr = [r for r in rows if r["kind"] == "fill"]

        def st(x):
            rr = [r["ret"] for r in x]
            return (len(rr), sum(v > 0 for v in rr) / len(rr) * 100 if rr else None,
                    ST.fmean(rr) if rr else None)
        n_m, w_m, a_m = st(main)
        n_f, w_f, a_f = st(fillr)
        n_a, w_a, a_a = (len(rets), sum(v > 0 for v in rets) / len(rets) * 100 if rets else None,
                         ST.fmean(rets) if rets else None)
        print(f"frac={frac:.2f}: mult={mult:.3f}x 总笔{n_a} 胜{w_a:.1f}% 均{a_a:+.2f}% | "
              f"主仓 n{n_m} 胜{w_m:.1f}% 均{a_m:+.2f}% | 补位 n{n_f} 胜{(w_f or 0):.1f}% 均{(a_f or 0):+.2f}%", flush=True)


if __name__ == "__main__":
    main()
