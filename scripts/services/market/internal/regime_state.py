# -*- coding: utf-8 -*-
"""regime_state.py — 多维市况状态向量（2026-11-07 用户批；零 token）

不是单标签分级，而是按交易日输出：
  趋势 / 广度 / 情绪 / 题材集中度 / 风格 / 外围 六维原始值 + 标准化分数，
  合成分数、四状态概率（冰点/普跌/分化/普涨）、持续性确认(hysteresis)后的状态与状态变化。

口径：
  - 每天只用 <= 当天收盘的数据；外围只用 tradeDate < 当天 的最新值（隔夜信息）；
  - 涨跌停按主板 10% / 创业科创 20% 判；ST 未单独按 5% 处理（与 regime_day 同口径，先保持可比）；
  - 概率是启发式先验，未经校准，只用于观察和路由特征，不硬切 skill；
  - 缺失维度标 missing，按可用维度重新加权，不补、不猜；
  - regime_day.py 仍是 baseline（旧单标签），本文件不覆盖它。

产物：downloads/market/regime/regime_state.json
用法：scripts/.venv/Scripts/python.exe -X utf8 scripts/services/market/internal/regime_state.py --since 2024-06-01
"""
import argparse
import bisect
import datetime as dt
import json
import math
import statistics as st
import sys
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "downloads" / "market" / "regime" / "regime_state.json"
LEGACY = ROOT / "downloads" / "market" / "regime" / "regime_days.json"
MKT = ROOT / "downloads" / "market"

MAIN = ("sh60", "sz00", "sz30", "sh68")
IDX = {"sh": "sh000001", "zz": "sh000852", "cy": "sz399006"}
WEIGHTS = {"trend": 0.25, "breadth": 0.25, "sentiment": 0.20, "theme": 0.05, "style": 0.10, "global": 0.15}
STATES = ("冰点", "普跌", "分化", "普涨")
HYST_P = 0.45      # 候选状态最低概率
HYST_MARGIN = 0.08  # 候选相对当前状态的最小概率差
HYST_DAYS = 2       # 连续确认天数


def db():
    sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"))
    import manual_backfill as mb
    return mb.db()


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _z(v, hist, min_n=20):
    """对历史分布做 z；样本不足返回 0 + warmup。只用 <= 前一天的历史，避免自己进分布。"""
    if v is None:
        return None, "missing"
    if len(hist) < min_n:
        return 0.0, "warmup"
    mu = st.fmean(hist)
    sd = st.pstdev(hist)
    if not sd:
        return 0.0, "flat"
    return (v - mu) / sd, "ok"


def _tanh(x, k=1.5):
    return math.tanh((x or 0.0) / k)


def _weighted(parts):
    """parts: {dim: score or None}; 缺失维度按可用权重归一。"""
    ok = {k: v for k, v in parts.items() if v is not None}
    if not ok:
        return None
    w = sum(WEIGHTS[k] for k in ok)
    return sum(WEIGHTS[k] * ok[k] for k in ok) / w


def _softmax(logp):
    m = max(logp.values())
    e = {k: math.exp(v - m) for k, v in logp.items()}
    s = sum(e.values())
    return {k: round(v / s, 4) for k, v in e.items()}


def _hhi(counts):
    n = sum(counts.values())
    if not n:
        return None, None, 0
    shares = [v / n for v in counts.values()]
    return round(sum(x * x for x in shares), 4), round(max(shares), 4), len(counts)


def _industry_map():
    """SW2021 二级行业；用当前归属做历史集中度代理（不是个股决策，标注 proxy）。"""
    c = db()
    try:
        cur = c.cursor()
        cur.execute("select code,l2_name from investment_market.stock_industry "
                    "where is_deleted=0 and classification='SW' and version='SW2021' "
                    "and l2_name is not null order by in_date")
        out = {}
        for code, l2 in cur.fetchall():
            if code and l2:
                out[str(code)] = str(l2)
        return out
    finally:
        c.close()


def _index_series(since):
    """{idx_key: {date: pct}} + {date: {idx_key: close}}"""
    c = db()
    try:
        cur = c.cursor()
        cur.execute("select trade_date,symbol,close,pre_close from investment_market.kline_day "
                    "where is_deleted=0 and symbol in (%s,%s,%s) and trade_date>=%s order by trade_date",
                    (*IDX.values(), since))
        pct, close = defaultdict(dict), defaultdict(dict)
        for d, sym, cl, pc in cur.fetchall():
            d, cl, pc = str(d), _num(cl), _num(pc)
            if cl is None or not pc:
                continue
            pct[sym][d] = (cl / pc - 1) * 100
            close[sym][d] = cl
        return pct, close
    finally:
        c.close()


def _global_series():
    """{symbol: {tradeDate: pct}}，只读本地 global_kline；没有的日期标 missing。"""
    out = defaultdict(dict)
    for f in MKT.glob("20*/global_kline.jsonl"):
        try:
            for line in f.open(encoding="utf-8", errors="replace"):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                sym, d = r.get("symbol"), str(r.get("tradeDate") or "")
                cl, pc = _num(r.get("close")), _num(r.get("preClose"))
                if sym and d and cl is not None and pc:
                    out[sym][d] = (cl / pc - 1) * 100
        except OSError:
            continue
    return out


def _global_at(gs, day):
    """用 tradeDate < day 的最新值（隔夜），避免把当天盘后才知道的外盘算进来。"""
    vals, used = {}, {}
    for sym in ("us.NDX", "us.IXIC", "us.SPX", "hk.HSI", "hk.HSTECH", "gl.A50", "jp.NKY"):
        m = gs.get(sym) or {}
        ds = sorted(d for d in m if d < day)
        if ds:
            vals[sym] = m[ds[-1]]
            used[sym] = ds[-1]
    return vals, used


def _mood_theme(day):
    """读当日 mood 最后一帧(<=15:00)的涨停题材；返回 HHI/top/n。没有文件返回 None。"""
    f = MKT / day / "mood.jsonl"
    if not f.exists():
        return None
    last = None
    try:
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get("t") or "") <= "15:00:00":
                last = r
    except OSError:
        return None
    if not last:
        return None
    counts = defaultdict(int)
    for row in last.get("up") or []:
        if isinstance(row, (list, tuple)) and len(row) >= 4:
            for t in str(row[3] or "").replace("＋", "+").replace("、", "+").replace("/", "+").replace("，", "+").replace(",", "+").split("+"):
                t = t.strip()
                if t:
                    counts[t] += 1
    hhi, top, n = _hhi(counts)
    if not n:
        return None
    return {"hhi": hhi, "top_share": top, "n": n, "top": sorted(counts.items(), key=lambda x: -x[1])[:5],
            "t": last.get("t"), "src": "mood.up[3]"}


def build(since="2024-06-01", until=None):
    import pymysql
    ind = _industry_map()
    idx_pct, idx_close = _index_series(since)
    gs = _global_series()
    legacy = {}
    try:
        legacy = json.loads(LEGACY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass

    hist = defaultdict(list)
    streak = defaultdict(int)
    closes = defaultdict(lambda: deque(maxlen=20))
    prev_zt = set()
    state, state_since, pending = None, None, 0
    out = {}
    prev_row = None

    conn = db()
    cur = conn.cursor(pymysql.cursors.SSCursor)
    cur.execute(
        "select trade_date,symbol,high,close,pre_close from investment_market.kline_day "
        "where is_deleted=0 and trade_date>=%s and pre_close>0 and ("
        "symbol like 'sh60%%' or symbol like 'sz00%%' or symbol like 'sz30%%' or symbol like 'sh68%%') "
        "order by trade_date,symbol", (since,))
    day = None
    agg = {}
    for d, sym, high, close, pre_close in cur:
        d = str(d)
        if until and d > until:
            break
        if d != day:
            if day:
                _finish_day(day, agg, out, hist, idx_pct, idx_close, gs, ind, legacy, prev_row)
                prev_zt = set(agg.get("zt_codes") or set())
                state, state_since, pending = _apply_hysteresis(day, out, state, state_since, pending)
                prev_row = out[day]
            day = d
            agg = {"n": 0, "up": 0, "zt": 0, "dt": 0, "touch_zt": 0, "broken": 0,
                   "max_board": 0, "ladder": defaultdict(int), "prem": [], "zt_ind": defaultdict(int),
                   "r20cm": [], "r10cm": [], "zt_codes": set()}
        hi, cl, pc = _num(high), _num(close), _num(pre_close)
        if cl is None or pc is None:
            continue
        code = str(sym)[-6:]
        pct = cl / pc - 1
        lim = round(pc * (1.2 if (sym.startswith("sz30") or sym.startswith("sh68")) else 1.1), 2)
        dlim = round(pc * (0.8 if (sym.startswith("sz30") or sym.startswith("sh68")) else 0.9), 2)
        is_zt = cl >= lim - 0.005
        touched = hi is not None and hi >= lim - 0.005
        agg["n"] += 1
        agg["up"] += 1 if cl > pc else 0
        agg["zt"] += 1 if is_zt else 0
        agg["dt"] += 1 if cl <= dlim + 0.005 else 0
        agg["touch_zt"] += 1 if touched else 0
        agg["broken"] += 1 if (touched and not is_zt) else 0
        if is_zt:
            streak[code] = streak.get(code, 0) + 1
            agg["max_board"] = max(agg["max_board"], streak[code])
            agg["ladder"][min(4, streak[code])] += 1
            agg["zt_codes"].add(code)
            if code in ind:
                agg["zt_ind"][ind[code]] += 1
        else:
            streak[code] = 0
        if code in prev_zt:
            agg["prem"].append(pct * 100)
        (agg["r20cm"] if (sym.startswith("sz30") or sym.startswith("sh68")) else agg["r10cm"]).append(pct * 100)
        closes[code].append(cl)
        if len(closes[code]) == 20:
            ma = st.fmean(closes[code])
            agg.setdefault("above20", [0, 0])
            agg["above20"][0] += 1 if cl > ma else 0
            agg["above20"][1] += 1
    if day:
        _finish_day(day, agg, out, hist, idx_pct, idx_close, gs, ind, legacy, prev_row)
        _apply_hysteresis(day, out, state, state_since, pending)
    cur.close()
    conn.close()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    return out


def _finish_day(day, agg, out, hist, idx_pct, idx_close, gs, ind, legacy, prev_row):
    n = max(1, agg.get("n", 0))
    up_ratio = agg.get("up", 0) / n
    zt, dtc = agg.get("zt", 0), agg.get("dt", 0)
    touched = agg.get("touch_zt", 0)
    broken_rate = agg.get("broken", 0) / touched if touched else None
    prem = agg.get("prem") or []
    prem_med = st.median(prem) if prem else None
    above20 = agg.get("above20") or [0, 0]
    above_ratio = above20[0] / above20[1] if above20[1] else None

    sh = idx_pct.get("sh000001", {})
    zz = idx_pct.get("sh000852", {})
    cy = idx_pct.get("sz399006", {})
    dates = sorted(sh)
    i = dates.index(day) if day in dates else -1

    def ret(k, back):
        m = {"sh": sh, "zz": zz, "cy": cy}[k]
        if day not in m or i < back:
            return None
        base = dates[i - back]
        if base not in m:
            return None
        # 累计收益率：用指数收盘价，不是日涨跌相加
        c0, c1 = idx_close[IDX[k]].get(base), idx_close[IDX[k]].get(day)
        return (c1 / c0 - 1) * 100 if c0 and c1 else None

    r5, r20 = ret("sh", 5), ret("sh", 20)
    sh_pct, zz_pct, cy_pct = sh.get(day), zz.get(day), cy.get(day)
    idx_dates = [d for d in sorted(idx_close[IDX["sh"]]) if d <= day]
    idx_ma20 = None
    if len(idx_dates) >= 20:
        vals = [idx_close[IDX["sh"]][d] for d in idx_dates[-20:]]
        idx_ma20 = idx_close[IDX["sh"]][day] > st.fmean(vals) if day in idx_close[IDX["sh"]] else None

    gvals, gused = _global_at(gs, day)
    gscore_parts = []
    for sym in ("us.NDX", "us.IXIC", "hk.HSI", "gl.A50"):
        if sym in gvals:
            gscore_parts.append(_tanh(gvals[sym] / 2.0, 1.0))
    global_score = st.fmean(gscore_parts) if gscore_parts else None

    # 维度原始值
    raw = {
        "trend": {"r5": r5, "r20": r20, "above_ma20": above_ratio, "idx_above_ma20": idx_ma20},
        "breadth": {"up_ratio": round(up_ratio, 4), "limit_up": zt, "limit_down": dtc,
                    "zt_minus_dt": zt - dtc, "n": agg.get("n", 0)},
        "sentiment": {"max_board": agg.get("max_board", 0),
                      "ladder": {str(k): v for k, v in sorted((agg.get("ladder") or {}).items())},
                      "broken_rate": None if broken_rate is None else round(broken_rate, 4),
                      "prev_zt_premium_median": None if prem_med is None else round(prem_med, 3)},
        "style": {"small_large": None if (zz_pct is None or sh_pct is None) else round(zz_pct - sh_pct, 3),
                  "growth_value": None if (cy_pct is None or sh_pct is None) else round(cy_pct - sh_pct, 3),
                  "cm20_minus_cm10": (round(st.fmean(agg["r20cm"]) - st.fmean(agg["r10cm"]), 3)
                                      if agg.get("r20cm") and agg.get("r10cm") else None)},
        "global": {k: round(v, 3) for k, v in gvals.items()} | {"used": gused},
    }
    mt = _mood_theme(day)
    if mt:
        raw["theme"] = {"hhi": mt["hhi"], "top_share": mt["top_share"], "n": mt["n"],
                        "top": mt["top"], "src": mt["src"], "t": mt["t"]}
    else:
        hhi, top, nt = _hhi(agg.get("zt_ind") or {})
        raw["theme"] = {"hhi": hhi, "top_share": top, "n": nt, "top": [], "src": "industry_proxy"}

    # z 分数（只用前一天及以前的历史）
    zt_z, zt_st = _z(raw["trend"]["r5"], hist["r5"])
    z20, z20_st = _z(raw["trend"]["r20"], hist["r20"])
    zabove, zabove_st = _z(raw["trend"]["above_ma20"], hist["above20"])
    zup, zup_st = _z(raw["breadth"]["up_ratio"], hist["up_ratio"])
    zdiff, zdiff_st = _z(raw["breadth"]["zt_minus_dt"], hist["zt_minus_dt"])
    zboard, zboard_st = _z(raw["sentiment"]["max_board"], hist["max_board"])
    zbro, zbro_st = _z(raw["sentiment"]["broken_rate"], hist["broken_rate"])
    zprem, zprem_st = _z(raw["sentiment"]["prev_zt_premium_median"], hist["prem"])
    zhhi, zhhi_st = _z(raw["theme"]["hhi"], hist["hhi"])
    zsmall, zsmall_st = _z(raw["style"]["small_large"], hist["small_large"])
    zgrowth, zgrowth_st = _z(raw["style"]["growth_value"], hist["growth_value"])
    zcm, zcm_st = _z(raw["style"]["cm20_minus_cm10"], hist["cm20"])

    trend = st.fmean([x for x in (_tanh(zt_z), _tanh(z20), _tanh(zabove), (1.0 if idx_ma20 else -1.0) if idx_ma20 is not None else None) if x is not None]) if any(x is not None for x in (zt_z, z20, zabove, idx_ma20)) else None
    breadth = st.fmean([x for x in (_tanh(zup), _tanh(zdiff)) if x is not None]) if (zup is not None or zdiff is not None) else None
    sentiment_parts = []
    if zboard is not None:
        sentiment_parts.append(0.35 * _tanh(zboard))
    if zbro is not None:
        sentiment_parts.append(-0.30 * _tanh(zbro))
    if zprem is not None:
        sentiment_parts.append(0.35 * _tanh(zprem))
    sentiment = sum(sentiment_parts) if sentiment_parts else None
    # 题材集中度只放大当前方向，不单独判好坏
    theme = None
    if zhhi is not None:
        theme = _tanh(zhhi) * (1.0 if (breadth or 0) >= 0 else -1.0)
    style = st.fmean([x for x in (_tanh(zsmall), _tanh(zgrowth), _tanh(zcm)) if x is not None]) if any(x is not None for x in (zsmall, zgrowth, zcm)) else None

    dims = {"trend": trend, "breadth": breadth, "sentiment": sentiment, "theme": theme,
            "style": style, "global": global_score}
    comp = _weighted(dims)

    # 概率：广度定主档（沿用旧“普跌/普涨/分化”的可见口径），多维合成分只调置信度；
    # 明确是启发式先验，不是校准概率。状态变化还要过 hysteresis。
    panic = dtc >= 30 and zt < 40
    if up_ratio <= 0.15:
        base = {"冰点": 1.2 if panic else 0.3, "普跌": 0.8 if panic else 1.2, "分化": -1.2, "普涨": -2.0}
    elif up_ratio <= 0.30:
        base = {"冰点": 0.4 if panic else -0.2, "普跌": 1.1, "分化": 0.1, "普涨": -1.5}
    elif up_ratio >= 0.70:
        base = {"冰点": -2.0, "普跌": -1.0, "分化": 0.2, "普涨": 1.0}
    elif up_ratio >= 0.55:
        base = {"冰点": -1.5, "普跌": -0.5, "分化": 0.8, "普涨": 0.3}
    else:
        base = {"冰点": -0.5, "普跌": 0.2, "分化": 0.8, "普涨": -0.5}
    c = comp or 0.0
    logp = dict(base)
    logp["普涨"] += 1.0 * c
    logp["冰点"] += -1.0 * c
    logp["普跌"] += -0.5 * c
    logp["分化"] -= 0.3 * abs(c)
    if panic:
        logp["冰点"] += 1.5
    probs = _softmax({k: v / 0.7 for k, v in logp.items()})

    missing = []
    for k, v in dims.items():
        if v is None:
            missing.append(k)
    if not mt:
        missing.append("theme:mood_missing→industry_proxy")
    if global_score is None:
        missing.append("global:no_global_kline_before_day")

    zmap = {
        "trend": {"r5": [zt_z, zt_st], "r20": [z20, z20_st], "above_ma20": [zabove, zabove_st]},
        "breadth": {"up_ratio": [zup, zup_st], "zt_minus_dt": [zdiff, zdiff_st]},
        "sentiment": {"max_board": [zboard, zboard_st], "broken_rate": [zbro, zbro_st],
                      "prev_zt_premium": [zprem, zprem_st]},
        "theme": {"hhi": [zhhi, zhhi_st]},
        "style": {"small_large": [zsmall, zsmall_st], "growth_value": [zgrowth, zgrowth_st],
                  "cm20_minus_cm10": [zcm, zcm_st]},
        "global": {"mean": [None if global_score is None else global_score, "ok" if global_score is not None else "missing"]},
    }
    zout = {k: {f: {"z": None if v[0] is None else round(v[0], 4), "status": v[1]} for f, v in d.items()}
            for k, d in zmap.items()}

    prev_state = prev_row.get("state") if prev_row else None
    repair = bool(prev_state in ("冰点", "普跌") and (up_ratio >= 0.55 or probs.get("普涨", 0) >= 0.35))
    flags = []
    if dtc >= 30 and zt < 40:
        flags.append("limit_down_panic")
    if broken_rate is not None and broken_rate >= 0.45:
        flags.append("broken_rate_high")
    if global_score is not None and global_score <= -0.5:
        flags.append("global_risk_off")
    if repair:
        flags.append("repair")
    row = {
        "schema": 1,
        "date": day,
        "as_of": f"{day}T15:00:00",
        "vector": {k: {"score": None if v is None else round(v, 4),
                       "raw": raw[k],
                       "z": zout[k]} for k, v in dims.items()},
        "composite": None if comp is None else round(comp, 4),
        "probs": probs,
        "state": None,
        "state_since": None,
        "changed": False,
        "repair": repair,
        "flags": flags,
        "hysteresis": {"candidate": max(probs, key=probs.get), "p": max(probs.values()),
                       "margin": None, "days": 0, "status": "init"},
        "legacy": {k: (legacy.get(day) or {}).get(k) for k in ("分级", "标签", "修复", "风格", "上证连阴")} if legacy.get(day) else None,
        "missing": missing,
        "source": {"kline_day": day, "index": "sh000001/sh000852/sz399006", "global": gused,
                   "industry": "SW2021.current_proxy"},
    }
    if prev_row:
        row["deltas"] = {k: (None if row["vector"][k]["score"] is None or prev_row["vector"][k]["score"] is None
                             else round(row["vector"][k]["score"] - prev_row["vector"][k]["score"], 3))
                         for k in dims}
    out[day] = row

    # 追加历史（今天的值不能用来标准化今天）
    hist["r5"].append(r5) if r5 is not None else None
    hist["r20"].append(r20) if r20 is not None else None
    hist["above20"].append(above_ratio) if above_ratio is not None else None
    hist["up_ratio"].append(up_ratio)
    hist["zt_minus_dt"].append(zt - dtc)
    hist["max_board"].append(agg.get("max_board", 0))
    hist["broken_rate"].append(broken_rate) if broken_rate is not None else None
    hist["prem"].append(prem_med) if prem_med is not None else None
    hist["hhi"].append(raw["theme"]["hhi"]) if raw["theme"].get("hhi") is not None else None
    hist["small_large"].append(raw["style"]["small_large"]) if raw["style"]["small_large"] is not None else None
    hist["growth_value"].append(raw["style"]["growth_value"]) if raw["style"]["growth_value"] is not None else None
    hist["cm20"].append(raw["style"]["cm20_minus_cm10"]) if raw["style"]["cm20_minus_cm10"] is not None else None
    return row


def _apply_hysteresis(day, out, state, state_since, pending):
    row = out[day]
    probs = row["probs"]
    cand = max(probs, key=probs.get)
    up = (row["vector"]["breadth"]["raw"] or {}).get("up_ratio")
    lu = (row["vector"]["breadth"]["raw"] or {}).get("limit_up") or 0
    ld = (row["vector"]["breadth"]["raw"] or {}).get("limit_down") or 0
    # 极端日快速通道：不是取消持续性确认，而是避免暴跌/暴涨当天还顶着反向状态。
    fast_off = up is not None and up <= 0.15 and (probs["冰点"] + probs["普跌"] >= 0.65)
    fast_on = up is not None and up >= 0.85 and probs["普涨"] >= 0.65
    fast_panic = ld >= 30 and lu < 40 and probs["冰点"] >= 0.45
    stale = state is not None and probs[state] < 0.10 and probs[cand] >= 0.45
    if state is None:
        state, state_since, pending = cand, day, 0
        status = "init"
    elif cand == state:
        pending, status = 0, "stable"
    elif stale:
        # 当前状态在今天的证据下几乎不可能（p<0.20），不再硬撑；仍要求候选 p>=0.45。
        state, state_since, pending, status = cand, day, 0, "stale_flip"
        row["changed"] = True
    elif fast_off or fast_on or fast_panic:
        state, state_since, pending, status = cand, day, 0, "fast_flip"
        row["changed"] = True
    else:
        margin = probs[cand] - probs[state]
        if probs[cand] >= HYST_P and margin >= HYST_MARGIN:
            pending += 1
        else:
            pending = 0
        if pending >= HYST_DAYS:
            state, state_since, pending, status = cand, day, 0, "flip"
            row["changed"] = True
        else:
            status = "pending"
        row["hysteresis"].update({"margin": round(margin, 4), "days": pending, "status": status})
    row["state"], row["state_since"] = state, state_since
    if status in ("init", "stable", "flip", "fast_flip", "stale_flip"):
        row["hysteresis"].update({"days": 0, "status": status})
    row["state_conf"] = probs.get(state)
    return state, state_since, pending


def _load():
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def get(D):
    return _load().get(D)


def prev(D):
    d = _load()
    ks = sorted(k for k in d if k < D)
    return (ks[-1], d[ks[-1]]) if ks else (None, None)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2024-06-01")
    ap.add_argument("--until", default=None)
    a = ap.parse_args()
    out = build(a.since, a.until)
    last = sorted(out)[-5:]
    print(f"{len(out)} 天 → {OUT}")
    for d in last:
        r = out[d]
        print(d, r["state"], r["probs"], "comp=", r["composite"], "changed=", r["changed"])


if __name__ == "__main__":
    main()
