# -*- coding: utf-8 -*-
"""signal_odds.py — 信号统计期望表(10/28 用户令: 提醒要有统计期望才推; 零 token)

口径: 信号出现时按信号价买入, 在"能卖的窗口"里摸到 买价 × (1 + TGT) 算盈利
  转债(11 / 12 开头, T+0): 信号之后到当天收盘的 3 秒盘口最高价
  正股(T+1): 次日日线最高价(downloads/market/<次日>/kline_day.jsonl)
另记"收盘卖"的平均收益(转债 = 当日最后价, 正股 = 次日收盘)当参考
分组: 信号 × 转债 / 正股; 全池回放(不分名单, emit 不过滤), 节流照实盘 Throttle
产物: results/_live/signal_odds.json {"tgt", "days", "rows": {"S1|cb": {n, win, avg_close}}}
用法: python signal_odds.py --days 2026-10-19,2026-10-20 [--tgt 1.0]   (每天一个进程并行跑: --one D → results/_live/_odds/<D>.json, 再 --merge)
"""
import argparse
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import signals as SG   # noqa: E402

MKT = ROOT / "downloads" / "market"
OUT = ROOT / "results" / "_live"
TGTS = (1, 2, 3, 5)   # 同时记几个目标的盈利率, 门槛目标用 --tgt / chain_flags SIG_ODDS_TGT
SELL_SIGS = {"S16", "S18", "S20"}   # 抢跑/高抛/首次跌停候选是风险信号：命中 = 之后跌到 -TGT


def next_day(D):
    ds = sorted(p.name for p in MKT.iterdir() if p.is_dir() and p.name[:2] == "20" and (p / "kline_day.jsonl").exists() and p.name > D)
    return ds[0] if ds else None


def day_hi(D):
    out = {}
    if not D:
        return out
    with (MKT / D / "kline_day.jsonl").open(encoding="utf-8") as fh:
        for l in fh:
            try:
                r = json.loads(l)
                sym, code = r["symbol"], r["symbol"][-6:]
                expected = ("sh" if code.startswith(("6", "5", "11")) else "bj" if code.startswith(("4", "8")) else "sz") + code
                if sym != expected:   # 指数与股票后六位可相同：sh000010 不得覆盖 sz000010
                    continue
                out[code] = (float(r["high"]), float(r["close"]), float(r["low"]))
            except (ValueError, KeyError, TypeError):
                continue
    return out


def row_bucket():
    return {"n": 0, "win": 0, "ret": 0.0, "rets": [], "fill": 0, "filln": 0, "fill_secs": [],
            **{f"w{g:g}": 0 for g in TGTS}}


def add_score(rows, key, px, extreme, cl, sell, tgt, fill=None):
    """同一计分器服务信号和基准；sell=True 时收益=规避后续下跌。fill=限价单 60 秒内能否成交。"""
    z = rows[key]
    z["n"] += 1
    z["win"] += int(extreme <= px * (1 - tgt / 100) if sell else extreme >= px * (1 + tgt / 100))
    z["ret"] += ((px / cl - 1) if sell else (cl / px - 1)) * 100
    z["rets"].append(((px / cl - 1) if sell else (cl / px - 1)) * 100)
    if fill is not None:      # fill = 挂买一价后多少秒排到(None = 没判)
        z["filln"] += 1
        z["fill"] += 1
        z["fill_secs"].append(float(fill))
    for g in TGTS:
        z[f"w{g:g}"] += int(extreme <= px * (1 - g / 100) if sell else extreme >= px * (1 + g / 100))


def _sec(t):
    try:
        h, m, s = map(int, str(t).split(":"))
        return h * 3600 + m * 60 + s
    except (ValueError, TypeError):
        return 0


def _t60(t):
    z = _sec(t) + 60
    return f"{z // 3600:02d}:{z % 3600 // 60:02d}:{z % 60:02d}"


def mood_regime(D):
    """按 mood.jsonl 的涨停家数分市况: ≥50 热 / ≤25 冷 / 中间不分组(样本够再做三档)"""
    p = MKT / D / "mood.jsonl"
    rows = []
    if p.exists():
        for line in p.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("t"):
                rows.append((str(r["t"]), r.get("zt")))

    def at(t):
        z = None
        for tt, zz in rows:
            if tt <= t:
                z = zz
        return "hot" if z is not None and z >= 50 else "cold" if z is not None and z <= 25 else None
    return at


def fill_map(D, evs):
    """限价买单 60 秒「排队」成交率: 信号那一刻挂在买一价(被动排队), 60 秒内成交价跌到买一 = 排到。
    用信号后第一帧的买一(b[0][0])当委托价; 没有买一就退回信号价。卖单不判(挂卖按卖一立刻成交)。"""
    want = defaultdict(list)
    for i, e in enumerate(evs):
        if e["sig"] in SELL_SIGS:
            continue
        want[e["code"]].append([e["t"], _t60(e["t"]), float(e["px"] or 0), i, 0, None])
    got = {}
    for r in SG.iter_rows(D):
        c = str(r.get("s", ""))[2:]
        w = want.get(c)
        if not w:
            continue
        t, p = r.get("t") or "", float(r.get("p") or 0)
        b = r.get("b") or []
        bid = float(b[0][0]) if b and b[0] and len(b[0]) > 0 else None
        for x in w:
            if x[4] == 2 or t < x[0]:
                continue
            if t > x[1]:
                x[4] = 2
                continue
            if x[5] is None:      # 第一帧: 定委托价(买一价)
                x[5] = bid if (bid and bid > 0) else x[2]
            if p > 0 and x[5] and p < x[5]:   # 严格跌破买一 = 前面的队列被吃完, 才轮到我们
                got[x[3]] = max(0, _sec(t) - _sec(x[0]))
                x[4] = 2
    return got


def one(D, tgt, fill=False):
    SG.load_yaml()
    SG.load_dyn(D)
    meta = SG.Meta(D)
    meta.sigmas()
    det = SG.Detector(D, meta, emit=None)
    th = SG.Throttle()
    evs, last, mx = [], {}, defaultdict(list)   # mx: 代码 → [(交易秒, 价)]
    for r in SG.iter_rows(D):
        for e in det.feed(r):
            if th.ok(e):
                evs.append(e)
        c, t, p = str(r.get("s", ""))[2:], r.get("t") or "", float(r.get("p") or 0)
        if p > 0 and "09:30:00" <= t <= "15:00:00" and c[:2] in ("11", "12"):
            mx[c].append((t, p))
            last[c] = p
    nd = next_day(D)
    hi = day_hi(nd)
    fills = fill_map(D, evs) if fill else {}
    reg = mood_regime(D)
    rows = defaultdict(row_bucket)
    for idx, e in enumerate(evs):
        c, px = e["code"], float(e["px"] or 0)
        if px <= 0:
            continue
        sell = e["sig"] in SELL_SIGS
        if c[:2] in ("11", "12"):
            after = [p for t, p in mx.get(c, []) if t > e["t"]]
            if not after:
                continue
            extreme, cl = (min(after) if sell else max(after)), last[c]
            k = "cb"
        else:
            if c not in hi:
                continue
            top, cl, low = hi[c]
            extreme = low if sell else top
            k = "stock"
        ix = SG.idx_now(D, e["t"])   # "上证 +0.52% / 创业板 …" → 分「上证此刻红 / 绿」两组(10/28 用户: 期望要分情况, 不能一个信号一个数)
        try:   # 11/5 用户令(→15/16): 指数分三档, ±0.3% 以内算平, 别把微红微绿都塞进 up/dn
            v_ix = float(ix.split("上证 ")[1].split("%")[0])
            bk = "up" if v_ix >= 0.3 else "dn" if v_ix <= -0.3 else "flat"
        except (IndexError, ValueError):
            bk = None
        mk = reg(e["t"]) if reg else None
        keys = [f"{e['sig']}|{k}"] + ([f"{e['sig']}|{k}|{bk}"] if bk else []) + ([f"{e['sig']}|{k}|{mk}"] if mk else [])
        f_ = fills.get(idx) if fill and not sell else None
        for kk in keys:
            add_score(rows, kk, px, extreme, cl, sell, tgt, fill=f_)
    # 同日、同 3 秒盘口池、同 09:25 起点的全量竞价基准；用于消融“只是当天整体强/弱”
    af = MKT / D / "auction_live_open.json"
    if af.exists():
        try:
            symbols = (json.loads(af.read_text(encoding="utf-8")).get("symbols") or {})
        except ValueError:
            symbols = {}
        for sym, s in symbols.items():
            c = sym[2:]
            if c not in det.st:
                continue
            px = float((s.get("fin") or {}).get("px") or 0)
            if px <= 0:
                continue
            cb = c[:2] in ("11", "12")
            if cb:
                after = [p for _, p in mx.get(c, [])]
                if not after:
                    continue
                high, low, cl = max(after), min(after), last[c]
                k = "cb"
            else:
                if c not in hi:
                    continue
                high, cl, low = hi[c]
                k = "stock"
            add_score(rows, f"BASE_AUCTION_BUY|{k}", px, high, cl, False, tgt)
            add_score(rows, f"BASE_AUCTION_SELL|{k}", px, low, cl, True, tgt)
    return {"D": D, "next": nd, "rows": dict(rows)}


def merge(files, tgt):
    tot = defaultdict(lambda: defaultdict(float))
    days = []
    for f in files:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        days.append(d["D"])
        for k, v in d["rows"].items():
            for kk, vv in v.items():
                if kk in ("rets", "fill_secs"):
                    if not isinstance(tot[k][kk], list):
                        tot[k][kk] = []
                    tot[k][kk].extend(vv)
                else:
                    tot[k][kk] += vv
    def stats(v):
        xs = sorted(v.get("rets") or [])
        fs = sorted(v.get("fill_secs") or [])
        q = lambda p: round(xs[int(p * (len(xs) - 1))], 3) if xs else None
        return {"n": int(v["n"]), "win": round(v["win"] / v["n"], 4) if v["n"] else None,
                "avg_close": round(v["ret"] / v["n"], 3) if v["n"] else None,
                "median": q(.5), "p10": q(.1), "p90": q(.9), "best": q(1), "worst": q(0),
                "fill_rate": round(v.get("fill", 0) / v["filln"], 4) if v.get("filln") else None,
                "fill_med_s": round(fs[len(fs) // 2], 1) if fs else None,
                "fill_p90_s": round(fs[min(len(fs) - 1, int(len(fs) * .9))], 1) if fs else None,
                **{f"win{g:g}": round(v.get(f"w{g:g}", 0) / v["n"], 4) for g in TGTS if v["n"]}}
    rows = {k: stats(v) for k, v in tot.items()}
    # 11/5 用户令(→15): S16/S18/S20 是风险信号, 绝对"命中"里含大盘 beta → 统一给同池拍卖基准的超额,
    # 并标 no_abs(展示层只报 edge, 不报绝对胜率)。
    for k, v in rows.items():
        parts = k.split("|")
        if parts[0].startswith("BASE_"):
            continue
        base_key = ("BASE_AUCTION_SELL|" if k.startswith(("S16|", "S18|", "S20|")) else "BASE_AUCTION_BUY|") + parts[1]
        base = rows.get(base_key) or {}
        if v.get("win1") is not None and base.get("win1") is not None:
            v["edge1"] = round(v["win1"] - base["win1"], 4)
        if parts[0] in ("S16", "S18", "S20"):
            v["no_abs"] = True
    res = {"tgt": tgt, "days": sorted(days), "built": dt.datetime.now().isoformat(timespec="seconds"), "rows": dict(sorted(rows.items()))}
    (OUT / "signal_odds.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--one")
    ap.add_argument("--merge", nargs="*")
    ap.add_argument("--tgt", type=float, default=1.0)
    ap.add_argument("--fill", action="store_true", help="加算限价买单 60 秒成交率(多扫一遍盘口, 慢一倍)")
    a = ap.parse_args()
    if a.one:
        (OUT / "_odds").mkdir(parents=True, exist_ok=True)
        r = one(a.one, a.tgt, fill=a.fill)
        (OUT / "_odds" / f"{a.one}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        print(a.one, "done", sum(v["n"] for v in r["rows"].values()))
    elif a.merge is not None:
        r = merge(a.merge or sorted(str(p) for p in (OUT / "_odds").glob("20*.json")), a.tgt)
        print(f"天: {r['days']}  目标 +{r['tgt']}%")
        for k, v in r["rows"].items():
            sell = k.startswith(("S16|", "S18|", "S20|", "BASE_AUCTION_SELL|"))
            sign = "−" if sell else "+"
            tail = "规避收益均值" if sell else "收盘卖均值"
            extra = ""
            if v.get("fill_rate") is not None:
                extra += f" 排到 {v['fill_rate'] * 100:.0f}%"
                if v.get("fill_med_s") is not None:
                    extra += f" 中位 {v['fill_med_s']:.0f}s/P90 {v['fill_p90_s']:.0f}s"
            if v.get("edge1") is not None:
                extra += f" 超额 {v['edge1'] * 100:+.1f}pt"
            print(f"  {k:22s} n={v['n']:5d}  " + "  ".join(f"{sign}{g}% {v.get(f'win{g}', 0) * 100:5.1f}%" for g in TGTS) + f"  {tail} {v['avg_close']:+.2f}% 中位 {v['median']:+.2f}% P10 {v['p10']:+.2f}% P90 {v['p90']:+.2f}% 最差 {v['worst']:+.2f}%{extra}")
