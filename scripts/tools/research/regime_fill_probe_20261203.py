# -*- coding: utf-8 -*-
"""regime_fill_probe_20261203.py — 市况代码化 + 沉淀映射 首轮探针（零 token，2.0）。

市场数据从 2026-10-09 起；样本 = 2026-10-09 ~ 2026-12-03（约 40 个交易日）。
市况（09:41 as-of，index_snap + 分钟 close vs preClose）：
  指数 = 上证/创业板/国证2000 相对昨收均值；广度 = 09:41 涨/跌家数比；涨停数 = 09:41 ≥涨停价只数。
  分档：强 (idx≥+0.25 且 breadth≥0.55) / 弱 (idx≤-0.25 或 breadth≤0.42) / 中性。
沉淀（只用 D 之前日线）：威科夫 spring/joc、蜡烛 hammer/engulf/star、题材热度(昨涨停≥3家)、股性 lu60。
映射：弱=spring 或 (hammer 且 pos≤0.3)；中性=joc 或 ((engulf|star) 且 题材热)；强=joc 且 题材热。
对照：all = 不看市况，任意沉淀全天可用。
入场 09:42 分钟 open；T+1 09:30–09:40:59 卖出（-6% / +8%武装回落2% / 截止）。
"""
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MKT = ROOT / "downloads" / "market"
END = "2026-12-03"
START = "2026-10-09"
IDX = ("sh000001", "sz399006", "sz399303")
G2_EMPTY = ["2026-10-26", "2026-10-29", "2026-11-03", "2026-11-06", "2026-11-12",
            "2026-11-13", "2026-11-18", "2026-11-19", "2026-11-25", "2026-11-27"]


def day_dirs(start, end):
    return sorted(p.name for p in MKT.glob("20??-??-??") if start <= p.name <= end
                  and (p / "kline_day.jsonl").exists() and (p / "kline_minute.jsonl").exists())


def load_day(day):
    out = {}
    for l in (MKT / day / "kline_day.jsonl").open(encoding="utf-8"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        out[str(r.get("symbol") or "")[2:]] = r
    return out


def load_minute(day):
    out = {}
    p = MKT / day / "kline_minute.jsonl"
    if not p.exists():
        return out
    for l in p.open(encoding="utf-8"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        s = str(r.get("symbol") or "")
        bt = str(r.get("barTime") or "")[11:16]
        if len(s) == 8 and len(bt) == 5:
            out.setdefault(s[2:], {})[bt] = r
    return out


def hot_theme_codes(prev):
    try:
        sys.path.insert(0, str(ROOT / "scripts/paperline/tools"))
        import theme_life as TLF
        from collections import Counter
        rows = [r for r in TLF.rows_canon() if r[0] == prev]
        hot = {th for th, n in Counter(r[1] for r in rows if r[5]).items() if n >= 3}
        return {str(r[3]) for r in rows if r[1] in hot and str(r[3]).isdigit()}
    except Exception:   # noqa: BLE001
        return set()


def feats(hist, D):
    rows = [r for (d, r) in hist if d < D][-60:]
    if len(rows) < 22:
        return None
    last = rows[-1]
    try:
        lo, hi, cl, op = float(last["low"]), float(last["high"]), float(last["close"]), float(last["open"])
        amt = float(last.get("amount") or 0)
    except (TypeError, ValueError, KeyError):
        return None
    if amt < 8e7:
        return None
    lu = sum(1 for r in rows if float(r.get("limitUp") or 0) > 0 and float(r.get("close") or 0) >= float(r["limitUp"]) - 0.005)
    prior = rows[-21:-1]
    box_hi = max(float(r["high"]) for r in prior)
    box_lo = min(float(r["low"]) for r in prior)
    pos = (cl - box_lo) / (box_hi - box_lo) if box_hi > box_lo else 0.5
    vol = float(last.get("volume") or 0)
    v85 = sorted(float(r.get("volume") or 0) for r in rows[:-1])[int(len(rows[:-1]) * 0.85)] if len(rows) > 2 else 0
    spring = lo < box_lo and cl > box_lo
    joc = cl > box_hi and vol >= v85 > 0
    rng = hi - lo or 1e-9
    body = abs(cl - op)
    hammer = (min(op, cl) - lo) >= 2 * body and (hi - max(op, cl)) <= body and cl >= lo + rng * 0.66
    engulf = star = False
    if len(rows) >= 2:
        p = rows[-2]
        engulf = float(p["close"]) < float(p["open"]) and cl > op and cl >= float(p["open"]) and op <= float(p["close"])
    if len(rows) >= 3:
        a, b = rows[-3], rows[-2]
        ao, ac, bo, bc = float(a["open"]), float(a["close"]), float(b["open"]), float(b["close"])
        star = ac < ao and abs(bc - bo) < abs(ac - ao) * 0.5 and cl > op and cl >= (ao + ac) / 2
    return {"lu60": lu, "pos": pos, "spring": spring, "joc": joc, "hammer": hammer, "engulf": engulf, "star": star}


def regime(D, kd, mn):
    p = MKT / D / "index_snap.jsonl"
    last = {}
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            s, t = str(r.get("s")), str(r.get("t") or "")
            if s in IDX and "09:30" <= t[:5] <= "09:41":
                last[s] = (float(r.get("p") or 0), float(r.get("pc") or 0))
    idxp = [(v[0] / v[1] - 1) * 100 for v in last.values() if v[0] > 0 and v[1] > 0]
    idx = ST.fmean(idxp) if idxp else 0.0
    up = dn = 0
    for c, bars in mn.items():
        bar = bars.get("09:41") or bars.get("09:40")
        r = kd.get(c)
        if not bar or not r:
            continue
        try:
            px, pc = float(bar["close"]), float(r.get("preClose") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        if pc > 0:
            up += px > pc
            dn += px < pc
    br = up / max(1, up + dn)
    lvl = "强" if (idx >= 0.25 and br >= 0.55) else ("弱" if (idx <= -0.25 or br <= 0.42) else "中性")
    return lvl, idx, br


def pick(D, cands, lvl, mode):
    def ok(f):
        if mode == "all":
            return f["spring"] or f["joc"] or f["hammer"] or f["engulf"] or f["star"]
        if lvl == "弱":
            return f["spring"] or (f["hammer"] and f["pos"] <= 0.3)
        if lvl == "强":
            return f["joc"] and f["hot"]
        return f["joc"] or ((f["engulf"] or f["star"]) and f["hot"])
    best = None
    for c, f in cands.items():
        if not ok(f):
            continue
        sc = (2 * f["spring"] + 2 * f["joc"] + f["hammer"] + f["engulf"] + f["star"]
              + f["hot"] + (f["lu60"] >= 2))
        if best is None or sc > best[0]:
            best = (sc, c)
    return best


def exit_with(mn, code, B):
    nb = mn.get(code) or {}
    win = [(hh, nb[hh]) for hh in sorted(nb) if "09:30" <= hh <= "09:40"]
    if not win:
        return None
    stop, act = B * 0.94, B * 1.08
    armed, peak = False, 0.0
    for hh, r in win:
        o, h, l, cl = float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])
        if o <= stop:
            return {"sell": o, "why": "T+1低开止损"}
        if h >= act:
            armed, peak = True, max(peak, h)
        if armed and cl <= peak * 0.98:
            return {"sell": cl, "why": "T+1回落2%"}
        if l <= stop:
            return {"sell": stop, "why": "T+1止损"}
    return {"sell": float(win[-1][1]["close"]), "why": "T+1窗口截止"}


def main():
    days = day_dirs("2026-09-01", END)
    ds = [d for d in days if START <= d <= END]
    hist = {}
    for d in days:
        for c, r in load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    trades = {"regime": [], "all": []}
    pending = []
    prev_d = None
    for i, D in enumerate(ds):
        kd = load_day(D)
        mnD = load_minute(D)
        for t in pending:
            r = exit_with(mnD, t["code"], t["buy"])
            if r:
                t.update(r)
                t["pnl"] = (r["sell"] * (1 - 0.0003) / (t["buy"] * (1 + 0.0003)) - 1) * 100
                trades[t["mode"]].append(t)
        pending = []
        lvl, idx, br = regime(D, kd, mnD)
        hot = hot_theme_codes(prev_d) if prev_d else set()
        cands = {}
        for c in mnD:
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            f = feats(hist.get(c, []), D)
            if f:
                f["hot"] = c in hot
                cands[c] = f
        for mode in ("regime", "all"):
            best = pick(D, cands, lvl, mode)
            if not best:
                continue
            sc, c = best
            bars = mnD.get(c) or {}
            ent = next((bars[hh] for hh in sorted(bars) if hh >= "09:42"), None)
            if ent is None:
                continue
            pending.append({"mode": mode, "D": D, "lvl": lvl, "idx": round(idx, 2),
                            "br": round(br, 2), "code": c, "sc": sc, "buy": float(ent["open"])})
        prev_d = D
    for mode in ("regime", "all"):
        ts = trades[mode]
        for label, sub in (("G2空仓10日", [t for t in ts if t["D"] in G2_EMPTY]), ("全期", ts)):
            rr = [t["pnl"] for t in sub]
            if not rr:
                continue
            srt = sorted(rr, reverse=True)
            nost = ST.fmean(srt[1:]) if len(srt) > 1 else srt[0]
            print(f"{mode} {label}: n={len(rr)} 胜{sum(x > 0 for x in rr) / len(rr) * 100:.1f}% "
                  f"均{ST.fmean(rr):+.2f}% 去最好1笔{nost:+.2f}% 合计{sum(rr):+.1f}% 最差{min(rr):+.1f}%", flush=True)
        print(f"  逐笔 {mode}:", flush=True)
        for t in ts:
            print(f"    {t['D']} {t['lvl']}(idx{t['idx']},br{t['br']}) {t['code']} buy{t['buy']:.2f} "
                  f"sell{t['sell']:.2f} {t['why']} {t['pnl']:+.1f}%", flush=True)


if __name__ == "__main__":
    main()
