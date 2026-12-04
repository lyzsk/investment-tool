# -*- coding: utf-8 -*-
"""signal_context.py — 信号情境包(11/7 建, 零 token): 把"这票现在处在什么情境"一次算齐

为什么: signal 只说明"发生了什么", 判决还要知道"在什么天气、什么位置、什么票性"。
本模块只做只读事实汇总, 不做买卖判断; 输出给 signal_grade.grade() 用。

口径(全部 as-of 事件时刻 t, 不偷看未来):
  时段       t 的交易时段(竞价/早盘/上午/午后/尾盘/尾盘竞价)
  缺口       D 日开盘价相对昨收 %(开盘价由调用方传入; 没有就 missing)
  板高       当日 mood≤t 涨停并集里本票的最高连板(themes_union); 无涨停=0
  题材角色   当日题材并集: 主线(家数=最多) / 支线 / 无题材; 另给前一日 15:00 的角色
  题材惯性   前一日 vs 前两日同题材家数: 新题材/发酵/退潮/平稳/无题材
  股性       前一日 stock_character.profile: 触板次数/封板率 → 妖活跃/炸板多/普通/未知
  前日市况   regime_state.json 前一交易日 state(冰点/普跌/分化/普涨) + 概率
  当下指数   调用方传 idx 字符串(如 "上证 +0.3% / 创业板 -0.2%")
  涨跌幅制度 由涨停价反推 10/20/30
  转债       code 前两位 11/12

缓存: regime 文件 10 分钟; 股性按 (code, 前一日); 题材由 world_snapshot 自己缓存。
用法(信号层):
  ctx = signal_context.build(D, code, t, px, prev, open_px=st.open, up=m.up, dn=m.dn, idx=idx_now(...))
  grade = signal_grade.grade(ev, ctx)
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"
REGIME = MKT / "regime" / "regime_state.json"
# world_snapshot 在 liveline/runtime; signals.py 的 sys.path 不含它, 这里显式加, 避免 import 失败后静默丢题材
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "runtime"))

_REG = {"t": 0.0, "rows": {}}
_CHAR = {}
_THEME_PREV = {}


def _load_regime():
    if time.time() - _REG["t"] > 600:
        try:
            _REG["rows"] = json.loads(REGIME.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _REG["rows"] = {}
        _REG["t"] = time.time()
    return _REG["rows"]


def prev_trade_day(D):
    """D 之前最近一个有 regime 记录的交易日; 没有 = None"""
    days = sorted(d for d in _load_regime() if d < D)
    return days[-1] if days else None


def _regime_of(day):
    r = _load_regime().get(day) or {}
    out = {
        "prev_regime": r.get("state"),
        "prev_regime_conf": r.get("state_conf"),
        "prev_regime_probs": r.get("probs"),
        "prev_regime_vector": {k: v.get("score") for k, v in (r.get("vector") or {}).items()},
    }
    try:   # 11/9 晚: 昨日大盘日内形态 + 状态转移(今日分级→明日概率), 给所有信号共用
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import regime_intraday as RI
        import regime_day as RD
        _, prow = RI.prev(day)
        out["prev_market_tag"] = (prow or {}).get("market_tag")
        t = RD.transitions()
        lab = (RD.get(day) or {}).get("分级")
        out["next_regime_probs"] = t.get(lab) if lab else None
    except Exception:   # noqa: BLE001
        out.setdefault("prev_market_tag", None)
        out.setdefault("next_regime_probs", None)
    return out


_AP = {}


def _auction_ctx(gap):
    """11/9 晚用户令：竞价后规律——gap 档 → 当日/次日分布（全市场历史 300 万+ 样本，不是只算当天）。"""
    if gap is None:
        return None
    if "d" not in _AP:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
            import auction_pattern as AP
            _AP["d"] = AP.query(gap)
        except Exception:   # noqa: BLE001
            _AP["d"] = None
    return _AP["d"]




_T1O = {}
def _t1_order_prev(code, day):
    """11/10 用户令：T+1 先后顺序——昨日最高点在前30分钟还是之后、冲高后回落多少。
    数据源 t1_order（分钟线 10/13 之后）；盘中查前一日，不偷看当天。"""
    if not day:
        return None
    key = (str(code), str(day))
    if key not in _T1O:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
            import t1_order as T1
            _T1O[key] = T1.query(code, day)
        except Exception:   # noqa: BLE001
            _T1O[key] = None
    return _T1O[key]


_SIMC = {}


def _similar_ctx(code, day):
    """情境相似统一复用 ontology.case_retrieval；返回可读的同格统计，不再引用隔离的简化实现。"""
    if not day:
        return None
    key = (str(code), str(day))
    if key not in _SIMC:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "core"))
            import case_retrieval as CR
            R = CR.retrieve(CR.query_situation(code, day, side="买"))
            text = CR.render(R)
            _SIMC[key] = {"source": "case_retrieval", "n": R.get("n_dp"),
                          "summary": next((x for x in text.splitlines() if "正率" in x), ""),
                          "text": text[:900]}
        except Exception:   # noqa: BLE001
            _SIMC[key] = None
    return _SIMC[key]


_KF = {}


def _kline_family(code, day):
    """11/9 晚用户令：K 线形态族（40 族 / 179k 样本）——给定票+截止日 → 族 + 同族次日统计。
    盘中查前一交易日（当天日线还没生成）；数据底座统一入口，signals / 自选 / 盯盘 / paper 共用。"""
    if not day:
        return None
    key = (str(code), str(day))
    if key not in _KF:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "services" / "kline" / "internal"))
            import shape_lib as SL
            r = SL.query(code, day)
            if r:
                g = r.get("全期") or {}
                _KF[key] = {"fam": r.get("fam"), "asof": r.get("asof"), "exact": r.get("exact"),
                            "n": r.get("n"), "票型": r.get("票型"),
                            "次日收": g.get("次日收 P25/中/P75"), "次日最高": g.get("次日最高 P25/中/P75")}
            else:
                _KF[key] = None
        except Exception:   # noqa: BLE001
            _KF[key] = None
    return _KF[key]


def _theme_today(D, t):
    """当日 mood≤t 的涨停并集: 本票题材/板高 + 题材家数表"""
    try:
        import world_snapshot as WS
        return WS.themes_union(D, t) or {}
    except Exception:   # noqa: BLE001
        return {}


def _theme_prev(day):
    """前一交易日 15:00 的题材热度(收盘口径); 缓存"""
    if day not in _THEME_PREV:
        try:
            import world_snapshot as WS
            _THEME_PREV[day] = WS.themes_now(day, "15:00:00") or {}
        except Exception:   # noqa: BLE001
            _THEME_PREV[day] = {}
    return _THEME_PREV[day]


def _theme_roles(D, code, t, prev_day):
    """→ (今日角色, 今日板高, 前日角色, 前日板高, 题材惯性, 题材名)"""
    u = _theme_today(D, t)
    info = (u.get("code") or {}).get(code) or {}
    ths = info.get("themes") or []
    tn = u.get("theme_n") or {}
    if ths:
        top = max(tn.values()) if tn else 0
        mine = max((tn.get(x, 0) for x in ths), default=0)
        role = "主线" if top and mine >= top else "支线"
        board = int(info.get("board") or 0)
        theme_name = max(ths, key=lambda x: tn.get(x, 0))
    else:
        role, board, theme_name = "无题材", 0, ""

    role_p, board_p, phase = "无题材", None, "无题材"
    p1 = prev_day
    p2 = None
    if p1:
        days = sorted(d for d in _load_regime() if d < p1)
        p2 = days[-1] if days else None
    t1 = _theme_prev(p1) if p1 else {}
    for x in t1.get("exact") or []:
        if any(str(m.get("code")) == code for m in x.get("members") or []):
            top1 = (t1.get("exact") or [{}])[0].get("n") or 0
            role_p = "主线" if (x.get("n") or 0) >= top1 else "支线"
            board_p = max(int(m.get("board") or 0) for m in x.get("members") or [] if str(m.get("code")) == code)
            theme_name = theme_name or str(x.get("theme") or "")
            n1 = x.get("n") or 0
            n2 = 0
            if p2:
                for y in (_theme_prev(p2).get("exact") or []):
                    if y.get("theme") == x.get("theme"):
                        n2 = y.get("n") or 0
                        break
            phase = "新题材" if n2 == 0 else "发酵" if n1 > n2 else "退潮" if n1 < n2 else "平稳"
            break
    return role, board, role_p, board_p, phase, theme_name


def _stock_char(code, prev_day):
    """前一日股性: 触板次数/封板率 → 妖活跃/炸板多/普通/未知"""
    key = (code, prev_day)
    if key in _CHAR:
        return _CHAR[key]
    try:
        import stock_character as SC
        p = SC.profile(code, prev_day)
        ev = len(p.get("events") or [])
        sealed = int(p.get("sealed") or 0)
        broken = int(p.get("broken") or 0)
        rate = sealed / ev if ev else None
        if ev == 0:
            char = "未知"
        elif broken >= 4 and rate is not None and rate < 0.5:
            char = "炸板多"
        elif ev >= 8 and rate is not None and rate >= 0.5:
            char = "妖/活跃"
        else:
            char = "普通"
        out = {"stock_char": char, "stock_events": ev, "stock_sealed": sealed,
               "stock_broken": broken, "stock_seal_rate": None if rate is None else round(rate, 3),
               "stock_max_board": p.get("max_board")}
    except Exception:   # noqa: BLE001
        out = {"stock_char": "未知", "stock_events": None, "stock_sealed": None,
               "stock_broken": None, "stock_seal_rate": None, "stock_max_board": None}
    _CHAR[key] = out
    return out


_PATH_CACHE = {"key": None, "offset": 0, "by": {}}


def _load_path(D):
    """读盘中分钟线：kline_minute_live.jsonl 优先（Java 每分钟 append），没有用收盘后的。
    增量读：记录上次偏移，只解析新增字节；换日/换文件时重置。盘中文件 15MB 也不会重复读。
    """
    f = MKT / D / "kline_minute_live.jsonl"
    if not f.exists():
        f = MKT / D / "kline_minute.jsonl"
    if not f.exists():
        return {}
    key = str(f)
    if _PATH_CACHE["key"] != key:
        _PATH_CACHE.update(key=key, offset=0, by={})
    try:
        size = f.stat().st_size
        if size < _PATH_CACHE["offset"]:   # 文件被重写
            _PATH_CACHE.update(offset=0, by={})
        if size == _PATH_CACHE["offset"]:
            return _PATH_CACHE["by"]
        with f.open("rb") as fh:
            fh.seek(_PATH_CACHE["offset"])
            data = fh.read()
            _PATH_CACHE["offset"] = fh.tell()
    except OSError:
        return _PATH_CACHE["by"]
    by = _PATH_CACHE["by"]
    for line in data.decode("utf-8", errors="ignore").splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        by.setdefault(j.get("symbol"), []).append(j)
    for v in by.values():
        v.sort(key=lambda x: str(x.get("barTime") or ""))
    return by


def _sym(code):
    return ("sh" if str(code).startswith(("6", "11", "5")) else "sz") + str(code)


def intraday_path(D, code, upto, prev, px, limit_pct=None):
    """当天连续内容（11/8 影子版：只记录，不进 a/b/c 判决）
    → {bars_n, day_high, day_low, day_open, vwap, above_vwap, path_tag,
       vol_trend, high_level, low_level, high_time, low_time}
    严格 as-of：只取 barTime <= upto 的 bar；缺数据 None。
    """
    bars = [b for b in (_load_path(D).get(_sym(code)) or [])
            if str(b.get("barTime") or "")[11:16] <= str(upto)[:5]]
    if not bars:
        return None
    try:
        highs = [float(b["high"]) for b in bars if b.get("high") is not None]
        lows = [float(b["low"]) for b in bars if b.get("low") is not None]
        vols = [float(b.get("volume") or 0) for b in bars]
        amts = [float(b.get("amount") or 0) for b in bars]
    except (KeyError, TypeError, ValueError):
        return None
    if not highs or not lows:
        return None
    hi, lo = max(highs), min(lows)
    vw = (sum(amts) / sum(vols)) if sum(vols) > 0 else None
    pv = float(prev) if prev else None
    pct = lambda x: (x / pv - 1) * 100 if pv else None   # noqa: E731
    # 路径分类：先判深V/冲高回落，再判方向
    hi_i = highs.index(hi)
    lo_i = lows.index(lo)
    end = float(bars[-1].get("close") or px)
    rel_hi, rel_lo, rel_end = pct(hi), pct(lo), pct(end)
    if rel_hi is not None and rel_lo is not None:
        rng = rel_hi - rel_lo
        if rng < 1.0:
            tag = "横盘"
        elif lo_i < len(bars) * 0.4 and rel_lo < -1.0 and rel_end >= rel_lo + 1.0:
            tag = "深V"
        elif hi_i < len(bars) * 0.4 and rel_hi > 1.0 and rel_end <= rel_hi - 1.0:
            tag = "冲高回落"
        elif rel_end >= rel_hi - 0.5 and rel_hi > 1.0:
            tag = "单边上涨"
        elif rel_end <= rel_lo + 0.5 and rel_lo < -1.0:
            tag = "跳水"
        else:
            tag = "其他"
    else:
        tag = "未知"
    # 量能趋势：后半段均量 / 前半段均量
    half = len(vols) // 2 or 1
    v1, v2 = sum(vols[:half]) / half, sum(vols[half:]) / max(1, len(vols) - half)
    vol_trend = "放量" if v1 and v2 >= v1 * 1.5 else "缩量" if v1 and v2 <= v1 * 0.6 else "平稳"
    return {
        "bars_n": len(bars),
        "day_high": hi, "day_low": lo,
        "day_open": float(bars[0].get("open") or 0) or None,
        "vwap": round(vw, 4) if vw else None,
        "above_vwap": bool(vw and px and float(px) >= vw),
        "path_tag": tag,
        "vol_trend": vol_trend,
        "high_level": water_level(rel_hi, limit_pct),
        "low_level": water_level(rel_lo, limit_pct),
        "high_time": str(bars[hi_i].get("barTime") or "")[11:16],
        "low_time": str(bars[lo_i].get("barTime") or "")[11:16],
    }


_RATIO_BANDS = [   # 按"占涨停幅度比例"分桶，10cm/20cm 通用；名称沿用 13 档语义
    (0.95, 99, "涨停"),
    (0.8, 0.95, ">8"),
    (0.6, 0.8, "6~8"),
    (0.4, 0.6, "4~6"),
    (0.2, 0.4, "2~4"),
    (0.02, 0.2, "0~2"),
    (-0.02, 0.02, "平"),
    (-0.2, -0.02, "−2~0"),
    (-0.4, -0.2, "−4~−2"),
    (-0.6, -0.4, "−6~−4"),
    (-0.8, -0.6, "−8~−6"),
    (-0.95, -0.8, "<−8"),
    (-99, -0.95, "跌停"),
]


def water_band(pct, limit_pct):
    """价格相对昨收 → (比例桶名, 相对位置 -1~1)
    比例 = pct / limit_pct；10cm 的 4~6 档与 20cm 的 8~12 档同属 0.4~0.6 桶，跨市场可比。
    缺数据返回 (None, None)，不猜。
    """
    if pct is None or not limit_pct:
        return None, None
    try:
        pos = float(pct) / float(limit_pct)
    except (TypeError, ValueError, ZeroDivisionError):
        return None, None
    for lo, hi, name in _RATIO_BANDS:
        if lo <= pos < hi:
            return name, round(pos, 3)
    return None, None


_BANDS_10 = [(9.5, 99, 6), (8, 9.5, 5), (6, 8, 4), (4, 6, 3), (2, 4, 2), (0.2, 2, 1),
             (-0.2, 0.2, 0), (-2, -0.2, -1), (-4, -2, -2), (-6, -4, -3), (-8, -6, -4), (-9.5, -8, -5), (-99, -9.5, -6)]
_BANDS_20 = [(19.5, 99, 12), (19, 19.5, 11), (18, 19, 10), (16, 18, 9), (14, 16, 8), (12, 14, 7),
             (10, 12, 6), (8, 10, 5), (6, 8, 4), (4, 6, 3), (2, 4, 2), (0.2, 2, 1),
             (-0.2, 0.2, 0), (-2, -0.2, -1), (-4, -2, -2), (-6, -4, -3), (-8, -6, -4),
             (-10, -8, -5), (-12, -10, -6), (-14, -12, -7), (-16, -14, -8), (-18, -16, -9),
             (-19, -18, -10), (-19.5, -19, -11), (-99, -19.5, -12)]


def water_level(pct, limit_pct):
    """→ 档位编号：水上正 / 平 0 / 水下负；10cm 为 ±6，20cm 为 ±12；缺数据 None"""
    if pct is None or not limit_pct:
        return None
    try:
        p = float(pct)
        lim = float(limit_pct)
    except (TypeError, ValueError):
        return None
    for lo, hi, lv in (_BANDS_20 if lim >= 15 else _BANDS_10):
        if lo <= p < hi:
            return lv
    return None


def _slot(t):
    t = str(t)[:5]
    if t < "09:30":
        return "竞价"
    if t < "10:00":
        return "早盘"
    if t < "11:30":
        return "上午"
    if t < "14:00":
        return "午后"
    if t < "14:57":
        return "尾盘"
    return "尾盘竞价"


def build(D, code, t, px, prev, open_px=None, up=None, dn=None, idx="", sigma=None, amp30=None):
    """构造情境包; 缺数据显式写 missing, 不猜。sigma/amp30 由调用方传(本票 σ5 / 30 日振幅中位)。"""
    D, code, t = str(D), str(code), str(t)
    missing = []
    prev_day = prev_trade_day(D)
    if not prev_day:
        missing.append("prev_regime")

    reg = _regime_of(prev_day) if prev_day else {"prev_regime": None}
    role, board, role_p, board_p, phase, theme_name = _theme_roles(D, code, t, prev_day)
    if role == "无题材" and role_p == "无题材":
        missing.append("theme")
    char = _stock_char(code, prev_day) if prev_day else {"stock_char": "未知"}

    gap = None
    if prev and open_px:
        gap = round((float(open_px) / float(prev) - 1) * 100, 2)
    else:
        missing.append("gap")

    limit_pct = None
    if prev and up:
        limit_pct = round((float(up) / float(prev) - 1) * 100)

    st_type = "未知"
    try:   # 11/8 用户令: 统计要按票型分层(短线炒作 vs 箱体 vs 趋势); 缺日线=未知, 不加权
        import stock_type as ST
        st_type = ST.classify(code, D)["type"]
    except Exception:   # noqa: BLE001
        pass

    ir = None
    try:   # 11/9 用户令: 盘中实时 regime, 不再只等收盘
        import intraday_regime as IR
        ir = IR.current(D, t)
    except Exception:   # noqa: BLE001
        pass

    pct_now = round((float(px) / float(prev) - 1) * 100, 2) if prev and px else None
    wb, wpos = water_band(pct_now, limit_pct)
    wl = water_level(pct_now, limit_pct)
    wb_open, _ = water_band(gap, limit_pct)
    wl_open = water_level(gap, limit_pct)
    path = intraday_path(D, code, t, prev, px, limit_pct)
    # 11/10：新底座字段缺失必须显式记录，不能靠静默 catch 伪装成已接入。
    for name, value in [("kline_family", _kline_family(code, prev_day)),
                        ("t1_order_prev", _t1_order_prev(code, prev_day)),
                        ("similar_ctx", _similar_ctx(code, D)),
                        ("auction_ctx", _auction_ctx(gap))]:
        if value is None:
            missing.append(name)

    out = {
        "D": D, "code": code, "t": t, "px": px,
        "time_slot": _slot(t),
        "gap_pct": gap,
        "board": board,
        "theme_role": role,
        "theme_role_prev": role_p,
        "theme_board_prev": board_p,
        "theme_phase": phase,
        "theme_name": theme_name,
        "limit_pct": limit_pct,
        "pct": pct_now,
        "water_level": wl,
        "water_band": wb,
        "water_pos": wpos,
        "water_open_level": wl_open,
        "water_open_band": wb_open,
        "water_low": None,    # 需要分钟线，由调用方补；缺数据不猜
        "water_high": None,
        "stock_type": st_type,
        "intraday_regime": ir,
        "intraday_path": path,
        "kline_family": _kline_family(code, prev_day),
        "t1_order_prev": _t1_order_prev(code, prev_day),
        "similar_ctx": _similar_ctx(code, D),
        "auction_ctx": _auction_ctx(gap),
        "sigma5": sigma,
        "amp30": amp30,
        "is_cb": code[:2] in ("11", "12"),
        "market_now": idx or "",
        **char, **reg,
        "missing": missing,
    }
    return out
