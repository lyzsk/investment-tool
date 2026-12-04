# -*- coding: utf-8 -*-
"""premarket_focus.py — 09:00 今日聚焦卡（2026-11-03 用户令；零 token）

不预测必涨；只把“今天该盯哪几只、为什么、用什么手法”压成一张卡：
  右侧连板 / 左侧低吸 / T+1 / T+0(转债)
持仓不占聚焦名额（用户自己会看，不重复列）；只用于从候选里排除。
名额动态：市场弱/梯队少 → 收缩；主线强/梯队完整 → 放宽；不固定只数。
每只票带“股性/炒作惯性”：近20日涨停次数、近期最高板、距最高板天数、
最近涨停距今天数、60日位置、MA5/10/20、当前是首板/连板/断板/触板未封。
手工优先级：scripts/services/liveline/internal/focus_watch.json（当天 low 列表优先，可写 why/cond/fail）。
数据：results/_live/<D>/{expect,watch_seed}.json + MySQL kline_day + 发哥 spec。
用法：python scripts/services/liveline/internal/premarket_focus.py [--date D] [--dry] [--push]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = ROOT / "results" / "_live"
SNAP = ROOT / "scripts" / "dfcf" / "snapshots"
sys.path[:0] = [str(ROOT / "scripts" / "paperline"), str(ROOT / "scripts" / "ontology" / "knowledge"),
                str(ROOT / "scripts" / "utils" / "hermes"), str(ROOT / "scripts" / "services" / "kline" / "internal"),
                str(ROOT / "scripts" / "services" / "market" / "internal")]


def jl(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def code_of(s):
    m = re.search(r"\((\d{6})\)", str(s))
    return m.group(1) if m else None


def name_of(s):
    s = re.sub(r"\((\d{6})\)", "", str(s)).strip()
    s = re.sub(r"\s+\d+板.*$", "", s).strip()
    s = re.sub(r"\s+最近.*$", "", s).strip()
    return s or str(s)


def holdings(day):
    try:
        import pack
        rs = pack.real_start(day) or {}
        return [{"code": c, "name": (p.get("name") or c), "qty": p.get("qty")} for c, p in (rs.get("positions") or {}).items()]
    except Exception:   # noqa: BLE001
        return []


def _sym(code):
    return ("sh" if str(code).startswith(("6", "11", "5")) else "sz") + str(code)


_DB = {}


def _db():
    if "c" not in _DB:
        try:
            import plan_review as PR
            _DB["c"] = PR.db()
        except Exception:   # noqa: BLE001
            _DB["c"] = None
    return _DB["c"]


def _bars(code, day, n=80):
    """MySQL investment_market.kline_day，取 day 及之前 n 根，升序；零 token。"""
    c = _db()
    if not c:
        return []
    try:
        cur = c.cursor()
        cur.execute(
            "select trade_date, open, high, low, close, pre_close, limit_up from investment_market.kline_day "
            "where symbol=%s and trade_date<=%s order by trade_date desc limit %s", (_sym(code), day, n))
        rows = cur.fetchall()
    except Exception:   # noqa: BLE001
        return []
    out = [{"d": str(r[0]), "open": float(r[1] or 0), "high": float(r[2] or 0), "low": float(r[3] or 0),
            "close": float(r[4] or 0), "pre": float(r[5] or 0), "up": float(r[6]) if r[6] else None}
           for r in rows if r[4] is not None]
    return list(reversed(out))


def _limit(r, code=None):
    if not r.get("up") or not r.get("close"):
        return False
    return abs(r["close"] - r["up"]) < 0.005


def _touch(r):
    return bool(r.get("up")) and r.get("high", 0) >= r["up"] - 1e-6


def _ma(xs, n):
    return sum(xs[-n:]) / n if len(xs) >= n else None


def stock_profile(code, day):
    """股性/炒作惯性：近期最高板、多久前、近20日涨停数、当前位置/均线、当前板型。"""
    bs = _bars(code, day)
    if not bs:
        return {}
    last = bs[-1]
    pct = (last["close"] / last["pre"] - 1) * 100 if last.get("pre") else None
    streak = 0
    for r in reversed(bs):
        if _limit(r, code):
            streak += 1
        else:
            break
    # 近 60 根里最高连板 & 最近一次涨停
    best, best_i, run = 0, None, 0
    for i, r in enumerate(bs[-60:]):
        if _limit(r, code):
            run += 1
            if run >= best:   # 同一最高板取最近一次，避免“最高1板(17日前)”这种误导
                best, best_i = run, i
        else:
            run = 0
    tbest, tbest_i, trun = 0, None, 0
    for i, r in enumerate(bs[-60:]):
        if _touch(r):
            trun += 1
            if trun >= tbest:   # 触板高度（含炸板），用于解释“2板炸”这类股性
                tbest, tbest_i = trun, i
        else:
            trun = 0
    zt20 = sum(1 for r in bs[-20:] if _limit(r, code))
    zt60 = sum(1 for r in bs[-60:] if _limit(r, code))
    touch20 = sum(1 for r in bs[-20:] if _touch(r))
    touch60 = sum(1 for r in bs[-60:] if _touch(r))
    last_zt_i = None
    for i in range(len(bs) - 1, max(-1, len(bs) - 61), -1):
        if _limit(bs[i], code):
            last_zt_i = i
            break
    last_touch_i = None
    for i in range(len(bs) - 1, max(-1, len(bs) - 61), -1):
        if _touch(bs[i]):
            last_touch_i = i
            break
    days_since_zt = (len(bs) - 1 - last_zt_i) if last_zt_i is not None else None
    days_since_touch = (len(bs) - 1 - last_touch_i) if last_touch_i is not None else None
    max_days_ago = (len(bs[-60:]) - 1 - best_i) if best_i is not None else None
    max_touch_days_ago = (len(bs[-60:]) - 1 - tbest_i) if tbest_i is not None else None
    win = bs[-60:]
    hi = max(r["high"] for r in win)
    lo = min(r["low"] for r in win)
    chg5 = (last["close"] / bs[-6]["close"] - 1) * 100 if len(bs) >= 6 else None
    chg20 = (last["close"] / bs[-21]["close"] - 1) * 100 if len(bs) >= 21 else None
    pos60 = (last["close"] - lo) / (hi - lo) * 100 if hi > lo else None
    closes = [r["close"] for r in bs]
    ma5, ma10, ma20 = _ma(closes, 5), _ma(closes, 10), _ma(closes, 20)
    # 当前板型
    touched = bool(last.get("up")) and last["high"] >= last["up"] - 1e-6
    if streak >= 2:
        typ = f"{streak}连板"
    elif streak == 1:
        typ = "首板(封住)"
    elif touched:
        typ = "触板未封"
    else:
        typ = "断板/回调"
    return {
        "pct": round(pct, 2) if pct is not None else None, "close": last["close"], "date": last["d"],
        "typ": typ, "streak": streak, "max_board": best, "max_board_days_ago": max_days_ago,
        "max_touch_board": tbest, "max_touch_days_ago": max_touch_days_ago,
        "zt20": zt20, "zt60": zt60, "touch20": touch20, "touch60": touch60,
        "days_since_zt": days_since_zt, "days_since_touch": days_since_touch,
        "pos60": round(pos60, 0) if pos60 is not None else None,
        "chg5": round(chg5, 1) if chg5 is not None else None,
        "chg20": round(chg20, 1) if chg20 is not None else None,
        "ma5": round(ma5, 2) if ma5 else None, "ma10": round(ma10, 2) if ma10 else None,
        "ma20": round(ma20, 2) if ma20 else None,
        "above_ma5": bool(ma5 and last["close"] >= ma5), "above_ma20": bool(ma20 and last["close"] >= ma20),
        "limit20": "20cm" if str(code).startswith(("30", "68")) else "10cm",
    }


def profile_line(p):   # 位置/形态，不冒充“股性”
    if not p:
        return "股性: 日线不足，未算"
    bits = [f"{p['limit20']} {p['typ']}（{p['date']} {p['pct']:+.2f}%）" if p.get("pct") is not None else f"{p['limit20']} {p['typ']}"]
    if p.get("max_board"):
        ago = p.get("max_board_days_ago")
        when = "（今天）" if ago == 0 else (f"（{ago}日前）" if ago is not None else "")
        txt = f"近60日最高封住{p['max_board']}板{when}"
        if p.get("max_touch_board", 0) > p["max_board"]:
            tago = p.get("max_touch_days_ago")
            twhen = "（今天）" if tago == 0 else (f"（{tago}日前）" if tago is not None else "")
            txt += f"；最高触板{p['max_touch_board']}板{twhen}未封"
        bits.append(txt)
    else:
        bits.append("近60日0次封住涨停" + (f"（触板{p['touch60']}次）" if p.get("touch60") else ""))
    bits.append(f"近20日封住涨停{p['zt20']}次/近60日{p['zt60']}次")
    if p.get("days_since_zt") is not None:
        bits.append(f"最近涨停{p['days_since_zt']}日前" if p["days_since_zt"] else "最近涨停=今天")
    elif p.get("days_since_touch") is not None:
        bits.append(f"最近触板{p['days_since_touch']}日前" if p["days_since_touch"] else "最近触板=今天")
    if p.get("pos60") is not None:
        bits.append(f"60日位置{p['pos60']:.0f}%")
    if p.get("chg20") is not None:
        bits.append(f"近20日{p['chg20']:+.1f}%")
    ma = []
    if p.get("ma5"):
        ma.append(("站上" if p.get("above_ma5") else "跌破") + f"MA5({p['ma5']})")
    if p.get("ma20"):
        ma.append(("站上" if p.get("above_ma20") else "跌破") + f"MA20({p['ma20']})")
    if ma:
        bits.append("/".join(ma))
    return "位置/形态: " + " · ".join(bits)


MD = ROOT / "md"


def _md_path(day):
    for f in sorted(MD.glob(f"*/{day}.md")):
        return f
    return None


def _theme_rows(text, theme):
    """取 md 里最后一个 `### <theme>` 表的行：[(board, is_limit)]；只认 6 位代码行。"""
    pos = [m.start() for m in re.finditer(rf"^###\s+.*{re.escape(theme)}.*$", text, re.M)]
    if not pos:
        return []
    block = text[pos[-1]:]
    nxt = re.search(r"^###\s+", block[4:], re.M)
    if nxt:
        block = block[:nxt.start() + 4]
    out = []
    for line in block.splitlines():
        if not line.startswith("|") or re.match(r"^\|\s*-+", line):
            continue
        if not re.search(r"(?<!\d)\d{6}(?!\d)", line):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        board_txt = cols[1] if len(cols) > 1 else ""
        nums = re.findall(r"(\d+)\s*板", board_txt)
        if nums:
            b = int(nums[-1])
        elif "首板" in board_txt:
            b = 1
        elif re.search(r"(\d+)\s*连板", board_txt):
            b = int(re.search(r"(\d+)\s*连板", board_txt).group(1))
        else:
            b = 0   # "--" / 非涨停
        out.append((b, b > 0))
    return out


def theme_history(theme, day, look=10):
    """近 look 个交易日 md 涨停表里的家数/最高板；用于看当前演进，不只 20 日均值。"""
    days = sorted(f.stem for f in MD.glob(f"*/20*.md") if f.stem <= day)[-look:]
    rows = []
    for d in days:
        p = _md_path(d)
        if not p:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        rs = _theme_rows(text, theme)
        rows.append({"d": d, "n": sum(1 for b, lim in rs if lim), "rows": len(rs), "max_board": max([b for b, _ in rs] or [0])})
    today = rows[-1] if rows else {"n": 0, "max_board": 0, "rows": 0, "d": day}
    prev = rows[-2]["n"] if len(rows) >= 2 else 0
    prev5 = [r["n"] for r in rows[-6:-1]] if len(rows) >= 2 else []
    stage = "无数据"
    if today["n"]:
        if all(x == 0 for x in prev5):
            stage = "首日"
        elif today["n"] > prev:
            stage = "发酵"
        elif today["n"] < prev:
            stage = "退潮/分歧"
        else:
            stage = "分歧"
    peak = max(rows, key=lambda r: (r["n"], r["max_board"])) if rows else today
    since_peak = len(rows) - 1 - rows.index(peak) if rows else None
    return {"theme": theme, "rows": rows, "today": today["n"], "prev": prev, "prev5": prev5,
            "stage": stage, "max_board": today["max_board"], "peak": peak["n"], "since_peak": since_peak}


def market_snapshot(day):
    p = _md_path(day)
    text = p.read_text(encoding="utf-8", errors="replace") if p else ""
    def g(pat, cast=str, last=True):
        ms = re.findall(pat, text)
        return cast(ms[-1]) if ms else None
    kc = re.findall(r"科创50指数[^。]{0,25}?(涨|跌)\s*([\d.]+)%", text)
    kc_v = (float(kc[-1][1]) * (1 if kc[-1][0] == "涨" else -1)) if kc else None
    return {
        "涨停": g(r"共\s*(\d+)\s*股涨停", int),
        "连板": g(r"连板股总数\s*(\d+)\s*只", int),
        "炸板": g(r"(\d+)\s*股封板未遂", int),
        "封板率": g(r"封板率为\s*(\d+)%", int),
        "科创50": kc_v,
        "缩量": g(r"成交额[\d.]+万亿[^。]{0,20}?缩量\s*(\d+)\s*亿", int),
    }


def index_mkt(day):
    """按 ontology 的 mkt 标签口径，用 MySQL 指数日线生成 11/3 的『上证/创业』档。"""
    try:
        import stock_character as SC
        c = SC._db()
        if not c:
            return None
        cur = c.cursor()
        cur.execute("select symbol, close, pre_close from investment_market.kline_day "
                    "where trade_date=%s and symbol in ('sh000001','sz399006')", (day,))
        d = {r[0]: (float(r[1]), float(r[2])) for r in cur.fetchall() if r[2]}
    except Exception:   # noqa: BLE001
        return None
    def lab(x):
        if x is None:
            return None
        return "≤−0.5" if x <= -0.5 else ("−0.5~0.5" if x < 0.5 else "≥0.5")
    sh = lab((d["sh000001"][0] / d["sh000001"][1] - 1) * 100) if "sh000001" in d else None
    cy = lab((d["sz399006"][0] / d["sz399006"][1] - 1) * 100) if "sz399006" in d else None
    return f"上证{sh}/创业{cy}" if sh and cy else None


def market_context(E, F, day, themes):
    """当前情境：今日情绪 + 近几日题材演进 + 是否高低切；不只看 20 日位置。"""
    D = E.get("D") or day   # 聚焦卡是 next day，盘面/题材演进用上一交易日 D
    snap = market_snapshot(D)
    parts = []
    if snap.get("涨停"):
        parts.append(f"涨停{snap['涨停']}/连板{snap.get('连板','?')}/炸板{snap.get('炸板','?')}/封板率{snap.get('封板率','?')}%")
    if snap.get("科创50") is not None:
        parts.append(f"科创50 {snap['科创50']:+.2f}%")
    if snap.get("缩量"):
        parts.append(f"成交缩量{snap['缩量']}亿")
    lines = [f"昨日盘面({D}): " + " · ".join(parts) if parts else f"昨日盘面({D}): md 快照未解析"]
    # 题材演进（只用 md 原始题材名，避免同义表把固态电池并进锂电池）
    ths = []
    seen = set()
    for th in themes:
        if not th or th in seen:
            continue
        seen.add(th)
        h = theme_history(th, D)
        ths.append(h)
    ths.sort(key=lambda h: (-h["today"], h["since_peak"] if h["since_peak"] is not None else 99))
    if ths:
        bits = []
        for h in ths:
            if h["today"]:
                bits.append(f"{h['theme']} {h['today']}家/{h['stage']}（昨{h['prev']}，最高{h['max_board']}板，峰值{h['peak']}，离峰{h['since_peak']}日）")
            else:
                bits.append(f"{h['theme']} 0家/无数据")
        lines.append("题材演进: " + " / ".join(bits))
    # 高低切/轮动：首日新题材 ≥5 家 + 老题材已多日/高位 → 标“疑似”
    firsts = [h for h in ths if h["stage"] == "首日" and h["today"] >= 5]
    olds = [h for h in ths if h["today"] >= 5 and (h["since_peak"] or 0) >= 1 and h["stage"] in ("退潮/分歧", "分歧")]
    if firsts and olds:
        lines.append(f"轮动判断(疑似): {'/'.join(h['theme'] for h in firsts)} 首日爆发，"
                     f"{'/'.join(h['theme'] for h in olds)} 已多日/高位分歧 → 疑似高低切，不把老题材当唯一主线")
    if F.get("market_note"):
        lines.append("情境备注(你的判断/待验证): " + F["market_note"])
    return lines


def us_concepts(day, limit=5):
    """当日 md 加红电报里与美股概念/板块相关的原文；只列原文，不做 A 股映射。
    用户 11/11: 聚焦卡用当日最新电报 + T-1 数据底座；越新越好；联网搜索由模型按需，卡片不自动搜。"""
    us_strict = ("美股", "纳指", "道指", "标普", "费半", "费城半导体", "美股盘前", "美股收盘", "隔夜全球要闻")
    us_names = ("英伟达", "台积电", "博通", "AMD", "高通", "恩智浦", "海力士", "闪迪",
                "CoreWeave", "OpenAI", "Anthropic", "特斯拉", "苹果", "微软", "谷歌", "亚马逊", "Meta")
    for p in sorted((ROOT / "md").glob(f"*/{day}.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"(?ms)^## 加红电报\s*$(.*?)(?=^## |\Z)", text)
        if not m:
            continue
        rows = []
        for line in m.group(1).splitlines():
            mm = re.match(r"-\s*\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\]\s*(.*)$", line.strip())
            if not mm:
                continue
            body = mm.group(3)
            hit = any(k in body for k in us_strict) or (
                any(k in body for k in us_names) and any(k in body for k in ("美股", "盘前", "隔夜", "纳斯达克")))
            if hit:
                body = re.sub(r"\]\(https?://[^)]+\)\s*$", "]", body).strip()
                rows.append((mm.group(2), body))
        if rows:
            rows.sort()
            return [f"{t} {body[:120]}" for t, body in rows[-limit:]]
    return []


def theme_map(E):
    """从 expect 的题材/梯队/断板观察里反查 code→题材（只用于卡片展示）。"""
    out = {}

    def put(s, th):
        c = code_of(s)
        if c and th:
            out.setdefault(c, th)

    for f in E.get("明日聚焦") or []:
        for s in f.get("梯队") or []:
            put(s, f.get("题材"))
    for p in E.get("题材预案") or []:
        for s in p.get("个股") or []:
            put(s, p.get("题材"))
    for k, rows in (E.get("种子池") or {}).items():
        for s in rows or []:
            put(s, {"断板观察": "断板观察", "续板": "续板"}.get(k, k))
    return out


def fage(day):
    p = ROOT / "downloads" / "wechat" / "fage" / day / "spec.md"
    if not p.exists():
        return []
    lines = [l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    # 11/5: 卡上去掉 markdown 前缀(【推演要点】), 只留可读内容
    return [re.sub(r"^【[^】]+】\s*", "", l) for l in lines][:8]


def add(out, seen, item):
    c = item.get("code")
    if c and c in seen:
        return
    if c:
        seen.add(c)
    out.append(item)


def risk_warn(day, items):
    """断板跌停预警（11/7 用户批；只展示，不改单）：读 forecast ledger 的 single_top1=跌停。"""
    import sqlite3
    codes = {str(x.get("code")) for x in items if x.get("code")}
    db = ROOT / "results" / "forecast" / "ledger.db"
    if not codes or not db.exists():
        return []
    try:
        c = sqlite3.connect(str(db))
        rows = c.execute(
            "select code,predicted,prob,issued_at from predictions "
            "where source='kline_v2' and kind='single_top1' and predicted='跌停' and prob>=20 "
            "and issued_at < ? order by issued_at", (f"{day}T09:00:00",)).fetchall()
        c.close()
    except Exception:   # noqa: BLE001
        return []
    latest = {}
    for code, pred, prob, issued in rows:
        if str(code) in codes:
            latest[str(code)] = (prob, issued)
    names = {str(x.get("code")): x.get("name") or "" for x in items}
    return [f"断板跌停预警: {names.get(code) or ''}({code}) top1=跌停 概率 {prob:g}%（断板组历史 n=25 命中 44%，只作风险提示）"
            for code, (prob, issued) in sorted(latest.items(), key=lambda x: -(x[1][0] or 0))]


_CASE = {}


def case_hint(code, day):
    """11/10：盘前候选附同情境案例摘要；复用 ontology.case_retrieval，失败返回空。"""
    key = (str(code), str(day))
    if key not in _CASE:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "core"))
            import case_retrieval as CR
            R = CR.retrieve(CR.query_situation(code, day, side="买"))
            txt = CR.render(R)
            _CASE[key] = next((x for x in txt.splitlines() if "正率" in x), "")
        except Exception:   # noqa: BLE001
            _CASE[key] = ""
    return _CASE[key]


_KF = {}


def kline_family(code, day):
    """K 线形态族 + 同族次日统计；盘中盘前都查 ≤day 的最近标签，显式保留 asof/exact。"""
    key = (str(code), str(day))
    if key not in _KF:
        try:
            import shape_lib as SL
            r = SL.query(code, day)
            if r:
                g = r.get("全期") or {}
                _KF[key] = {"fam": r.get("fam"), "asof": r.get("asof"), "exact": r.get("exact"),
                            "n": g.get("n"), "次日收": g.get("次日收 P25/中/P75"),
                            "次日最高": g.get("次日最高 P25/中/P75")}
            else:
                _KF[key] = None
        except Exception:  # noqa: BLE001
            _KF[key] = None
    return _KF[key]


def kline_line(x):
    k = (x or {}).get("kline")
    if not k:
        return ""
    return (f"K线族 {k.get('fam')}（asof {k.get('asof')} exact={k.get('exact')}）"
            f" 同族次日收 {k.get('次日收')} / 次日最高 {k.get('次日最高')} n={k.get('n')}")


def latest_zixuan_plan(day):
    """11/10：读取前一晚自选结构化计划，供次日早盘聚焦复用；找不到返回空。
    11/11 用户批：必须校验 plan.target_date == day，不能只按目录名取最新——
    缺当天 plan 时若回退到更早文件，会把前一天的候选当成今天的。
    """
    fs = sorted(p for p in LIVE.glob("20*/zixuan_plan.json") if p.parent.name < day)
    for p in reversed(fs):
        j = jl(p, {})
        if str(j.get("target_date") or "") == str(day):
            return j
    return {}


def build(day):
    E = jl(LIVE / day / "expect.json", {}) or {}
    W = jl(LIVE / day / "watch_seed.json", {}) or {}
    H = holdings(day)
    try:
        import common as CS
        names = CS.names(day)
    except Exception:
        names = {}
    thm = theme_map(E)
    F = (jl(ROOT / "scripts" / "services" / "liveline" / "internal" / "focus_watch.json", {}) or {}).get(day, {})
    user_low = F.get("low") or []
    hold = {x["code"] for x in H if x.get("code")}
    try:   # 快照里的防守仓也排除（不列，只防止重复推荐）
        last = sorted(SNAP.glob("20*_成交_*.txt"))[-1]
        if "601988" in last.read_text(encoding="utf-8", errors="replace"):
            hold.add("601988")
    except (OSError, IndexError):
        pass
    focus = E.get("明日聚焦") or []
    ladder = W.get("ladder") or {}
    total_board = sum(int(v) for v in ladder.values()) if ladder else 0
    weak = total_board <= 60
    n_right = 2 if weak else 4
    n_left = max(2 if weak else 3, len(user_low))
    n_t1 = 1 if weak else 2
    n_t0 = 2
    seen, right, left, t1, t0 = set(), [], [], [], []
    pcache = {}

    def prof(c):
        if c not in pcache:
            pcache[c] = stock_profile(c, day)
        return pcache[c]

    def item(c, name, why, **kw):
        x = {"code": c, "name": name or c, "why": why, "theme": kw.pop("theme", None) or thm.get(c)}
        x.update(kw)
        x["profile"] = prof(c)
        x["case_hint"] = case_hint(c, day)
        x["kline"] = kline_family(c, E.get("D") or day)
        return x

    # 0) 用户当天手工优先级：低吸先放，且不占自动名额
    for u in user_low:
        c = str(u.get("code") or "")
        if c and c not in seen:
            add(left, seen, item(c, u.get("name") or names.get(c) or c, u.get("why") or "手工优先级",
                                cond=u.get("cond"), fail=u.get("fail")))
    # 0b) 昨晚自选计划优先进入次日候选：真正连板归右侧，首板/回踩归左侧；持仓仍排除，后续原候选去重。
    zp = latest_zixuan_plan(day)
    for th in zp.get("themes") or []:
        for s in th.get("stocks") or []:
            c = str(s.get("code") or "")
            if not c or c in hold or c in seen or s.get("role") == "跟风":
                continue
            why = f"昨晚自选：{th.get('theme')} {th.get('stage')}·{s.get('role')}；早盘需竞价确认"
            x = item(c, s.get("name") or names.get(c) or c, why, theme=th.get("theme"),
                     cond="竞价/承接确认后再做", fail="题材退潮或个股跌破前低")
            if (x.get("profile") or {}).get("streak", 0) >= 2 and len(right) < n_right:
                add(right, seen, x)
            elif len(left) < n_left:
                add(left, seen, x)
    # 右侧：主线梯队里板高最高的（排除持仓）
    for f in focus:
        for s in f.get("梯队") or []:
            c = code_of(s)
            if c and c not in hold and len(right) < n_right:
                add(right, seen, item(c, name_of(s), f"{f.get('题材')} 主线梯队", theme=f.get("题材")))
    # T+1：续板梯队（2板以上）
    for s in (E.get("种子池") or {}).get("续板") or []:
        c = code_of(s)
        if c and c not in hold and len(t1) < n_t1:
            add(t1, seen, item(c, name_of(s), "续板/趋势"))
    # 左侧：断板观察 + 今天新题材（排除持仓；用户 low 已在前面占位）
    for s in (E.get("种子池") or {}).get("断板观察") or []:
        c = code_of(s)
        if c and c not in hold and len(left) < n_left:
            add(left, seen, item(c, name_of(s), "断板回踩观察"))
    for p in E.get("题材预案") or []:
        for s in p.get("个股") or []:
            c = code_of(s)
            if c and c not in hold and len(left) < n_left:
                add(left, seen, item(c, name_of(s), f"新题材 {p.get('题材')}", theme=p.get("题材")))
    # T+0：转债候选
    for c, th in ((E.get("候选") or {}).get("转债") or []):
        if len(t0) < n_t0 and c not in hold:
            try:
                import a_rules as AR
                nm = (AR.sec_info(c) or {}).get("name")
            except Exception:
                nm = None
            x = item(c, nm or names.get(c) or f"转债{c}", f"T+0 {th}", theme=th)
            x["profile"] = {}   # 转债不套正股股性
            add(t0, seen, x)

    # 股性（历史涨停/炸板行为）单独取；只对左侧低吸和右侧连板算，T+0 转债不算
    try:
        import stock_character as SC
        D = E.get("D") or day
        for x in left + right:
            if x.get("profile"):   # T+0 的 profile 已置空
                co = SC.profile(x["code"], D)
                x["character_obj"] = co
                x["character"] = co.get("text")
        # 情境硬约束：题材退潮 + 高标 → 只反抽；首日 + 当日尾盘炸 → 次日先看负反馈
        states = {}
        for x in left + right:
            th = x.get("theme")
            if th and th not in states:
                states[th] = theme_history(th, D)
        import context_odds as CO
        zt_n = market_snapshot(D).get("涨停")
        mkt = index_mkt(D)
        for x in left:
            ev = (x.get("character_obj") or {}).get("events") or []
            board = "20cm" if str(x["code"]).startswith(("30", "68")) else "10cm"
            od = CO.brief(ev, D, board, zt_n, mkt)
            if od:
                x["odds"] = od["text"]
        for x in left:
            st = states.get(x.get("theme"))
            if not st:
                x["guard"] = "情境缺口：该题材近几日家数没算到，不能按“主线”给高置信"
                continue
            x["ctx"] = f"{st['theme']} {st['stage']}（{st['today']}家/昨{st['prev']}，最高{st['max_board']}板，离峰{st['since_peak']}日）"
            pb = (x.get("profile") or {}).get("max_board") or 0
            ev = (x.get("character_obj") or {}).get("events") or []
            if st["stage"] in ("退潮/分歧", "退潮") and pb >= 3:
                x["guard"] = "高标退潮：只做反抽，不做趋势低吸；仓位降一档"
            elif st["stage"] == "首日" and any(e.get("tail") and e.get("d") == D for e in ev):
                x["guard"] = "首日尾盘炸板：次日先按负反馈，不抢开盘；只做回踩承接"
            elif st["stage"] == "首日":
                x["guard"] = "首日新题材：只做回踩，不追一致高开"
    except Exception:   # noqa: BLE001
        pass

    lines = [f"【09:00 今日聚焦 · {day}】", ""]
    mood = E.get("情绪聚焦(近5日)") or []
    if mood:
        lines.append("情绪: " + " / ".join(mood[:3]))
    # 11/4 用户批: 字辈退潮要能一眼看到(今天 yang 字辈退潮聚焦卡没覆盖, 用户靠发哥才知道)
    zb = W.get("zibei") or []
    if zb:
        parts = []
        for z in zb[:3]:
            chars = "/".join(z.get("chars") or [])
            lift = z.get("lift")
            st = "强" if (lift or 0) >= 3 else "退潮" if (lift or 0) < 1.5 else "中性"
            parts.append(f"{z.get('py')}({chars}) 成员{z.get('n')} lift={lift} sync3={z.get('sync3')} [{st}]")
        lines.append("字辈: " + " / ".join(parts))
    lines.append(f"昨日梯队: 4板{ladder.get('4', 0)} · 3板{ladder.get('3', 0)} · 2板{ladder.get('2', 0)} · 1板{ladder.get('1', 0)} → 名额: 右{n_right}/左{n_left}/T+1 {n_t1}/T+0 {n_t0}（动态，弱市收缩；持仓不列入）")
    fs = fage(day)
    if zp.get("themes"):
        lines += ["昨晚计划: " + " / ".join(f"{x.get('theme')}({x.get('stage')})" for x in zp["themes"]) + "；以下候选已先按昨晚计划去重"]
        zv = zp.get("verification") or {}
        zs = zv.get("stats") or {}
        if zs.get("n"):
            lines.append(f"前次验证({zv.get('verified_date')}): 买入腿 n={zs.get('n')}，冲高概率 {zs.get('冲高概率')}")
    if fs:
        lines += ["发哥盘前: " + "；".join(fs[:4])]
    else:
        lines += ["发哥盘前: spec 未生成/未到，今天不硬编外围判断"]
    uc = us_concepts(day)
    if uc:
        lines += ["", "美股概念(电报原文, 仅参考, 不映射): " + " / ".join(uc)]
    else:
        lines += ["", "美股概念: 当日电报暂未解析（需要更细概念，模型按需联网检索）"]

    # 11/4 用户批: 隔夜外围 → A股方向(机械, premarket_global.py)
    # 11/5 修: 原"文件不存在才补"会沿用前一晚 21:00 抓的旧快照(那时美股当天还没收盘),
    #          隔夜线永远落后一个美股交易日(11/5 实际: AI硬件 -2.68% 被显示成 +2.63%);
    #          抓取时间不是当天或早于 05:00(美股收盘) → 重抓
    try:
        import datetime as _dt
        import subprocess as _sp
        pg_path = ROOT / "downloads" / "market" / day / "premarket_global.json"
        pg = jl(pg_path, {})
        try:
            cap = _dt.datetime.fromisoformat(str(pg.get("抓取时间") or ""))
            stale = cap.date() != _dt.date.fromisoformat(day) or (cap.hour, cap.minute) < (5, 0)
        except ValueError:
            stale = True
        if stale or not pg_path.exists():
            _sp.run([str(ROOT / "scripts" / "venv" / "Scripts" / "python.exe"), "-X", "utf8",
                     str(ROOT / "scripts" / "services" / "market" / "internal" / "premarket_global.py"), "--date", day],
                    cwd=str(ROOT), timeout=60, capture_output=True)
            pg = jl(pg_path, {})
        if pg.get("聚焦卡一行"):
            lines += ["", pg["聚焦卡一行"]]
    except Exception:   # noqa: BLE001
        pass

    themes = [x.get("theme") for x in (left + right) if x.get("theme")]
    themes += [x for x in (F.get("themes") or []) if x]
    lines += [""] + market_context(E, F, day, themes)
    # market-skill 统一语义层：只作约束/刹车，不代替个股
    try:
        import market_knowledge as MK
        sel = left + right
        ths = list(dict.fromkeys([x.get("theme") for x in sel if x.get("theme")]))[:3]
        stages = [(theme_history(t, day).get("stage") or "") for t in ths]
        b = max([((x.get("profile") or {}).get("max_board") or 0) for x in sel] or [0])
        zt = market_snapshot(day).get("涨停")
        mk = MK.brief({"market": f"涨停{zt}家" if zt is not None else "",
                       "emotion": " ".join(stages), "theme": " ".join(ths), "theme_stage": " ".join(stages),
                       "board": f"{b}板" if b else "", "timing": "09:00盘前",
                       "text": " ".join(str(x.get("why") or "") for x in sel), "purpose": "card"}, top=3)
        if mk:
            lines += ["", "市场共性规则（只作约束，不代替个股）:"] + mk
    except Exception:  # noqa: BLE001
        pass
    if F.get("theme_note"):
        lines += ["", "题材催化: " + F["theme_note"]]
    if left:
        lines += ["", f"左侧低吸（{len(left)}）:"]
        for x in left:
            head = f"· {x['name']}({x['code']})" + (f" {x['theme']}" if x.get("theme") else "")
            lines.append(head)
            if x.get("ctx"):
                lines.append("  情境: " + x["ctx"])
            if x.get("guard"):
                lines.append("  约束: " + x["guard"])
            if x.get("character"):
                lines.append("  股性(历史行为): " + x["character"])
            if x.get("odds"):
                lines.append("  概率底座: " + x["odds"])
            if x.get("case_hint"):
                lines.append("  相似案例: " + x["case_hint"])
            lines.append("  " + profile_line(x.get("profile")))
            if kline_line(x):
                lines.append("  " + kline_line(x))
            if x.get("why"):
                lines.append("  逻辑: " + x["why"])
            if x.get("cond") or x.get("fail"):
                extra = []
                if x.get("cond"):
                    extra.append("条件: " + x["cond"])
                if x.get("fail"):
                    extra.append("失效: " + x["fail"])
                lines.append("  " + "；".join(extra))
    # 11/4 用户批: 判断与推荐一致——退潮题材的票不算"低吸", 单独列"反抽观察"
    rebound = [x for x in left if "高标退潮" in str(x.get("guard") or "")]
    if rebound:
        left = [x for x in left if x not in rebound]
        lines += ["", f"反抽观察（{len(rebound)}，退潮期：只反抽不低吸）:"]
        for x in rebound:
            lines.append(f"· {x['name']}({x['code']})" + (f" {x['theme']}" if x.get("theme") else "") + " — " + profile_line(x.get("profile")))
            if kline_line(x):
                lines.append("  " + kline_line(x))
            if x.get("ctx"):
                lines.append("  情境: " + x["ctx"])
            if x.get("guard"):
                lines.append("  约束: " + x["guard"])
    if right:
        lines += ["", f"右侧/连板（{len(right)}）:"]
        for x in right:
            lines.append(f"· {x['name']}({x['code']})" + (f" {x['theme']}" if x.get("theme") else "") + " — " + profile_line(x.get("profile")))
            if kline_line(x):
                lines.append("  " + kline_line(x))
            if x.get("why"):
                lines.append("  逻辑: " + x["why"])
            if x.get("case_hint"):
                lines.append("  相似案例: " + x["case_hint"])
    if t1:
        lines.append(f"T+1 续板/趋势（{len(t1)}）: " + " / ".join(f"{x['name']}({x['code']})" for x in t1))
    if t0:
        lines.append(f"T+0 转债（{len(t0)}）: " + " / ".join(f"{x['name']}({x['code']})" for x in t0))
    warns = risk_warn(day, right + left + t1 + t0)
    if warns:
        lines += [""] + warns
    lines += ["", "不追/回避: " + ("高标断板、无题材跟风、竞价弱转强失败" if weak else "非主线杂毛、缩量跟风")]
    lines += ["纪律: 只做条件，不预设必涨；每只写失效点；弱市名额自动收缩；持仓自己处理，不占聚焦。",
              "来源: focus_watch/expect/watch_seed/kline_day/发哥 spec；代码过规则，人工裁决。"]
    return {"date": day, "weak": weak, "caps": {"right": n_right, "left": n_left, "t1": n_t1, "t0": n_t0},
            "right": right, "left": left, "t1": t1, "t0": t0, "text": "\n".join(lines)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--ensure", action="store_true", help="当天已成功推送过就静默退出（给 fage 后触发 + 09:00 兜底共用）")
    ap.add_argument("--force", action="store_true", help="忽略当天已推送状态，强制重发")
    ap.add_argument("--source", default="premarket_focus")
    a = ap.parse_args()
    import datetime as dt
    import os
    import time
    day = a.date or dt.date.today().isoformat()
    state = LIVE / day / "premarket_focus_state.json"
    lock = LIVE / day / "premarket_focus.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    # 同一时刻只允许一个进程做卡（Hermes fage 触发 / 09:00 兜底可能撞车）
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{os.getpid()} {time.time():.0f}".encode())
        os.close(fd)
    except FileExistsError:
        try:
            age = time.time() - lock.stat().st_mtime
            # 11/6 修: 09:00 兜底进程被 Task Scheduler 提前结束后留下锁，旧逻辑只看 600 秒，
            #          导致 09:01 的手工/备用触发静默跳过；现在先看 PID 是否还活着，死了立刻回收。
            try:
                pid = int(lock.read_text(encoding="utf-8").split()[0])
            except (OSError, ValueError, IndexError):
                pid = None
            alive = True
            if pid:
                try:
                    import subprocess as _sp0
                    txt = _sp0.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                                   timeout=5, creationflags=getattr(_sp0, "CREATE_NO_WINDOW", 0)).stdout
                    alive = str(pid) in txt
                except Exception:   # noqa: BLE001
                    alive = True    # 查不到就当还活着，保守
            if age > 600 or (pid and not alive):
                lock.unlink()
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {time.time():.0f}".encode())
                os.close(fd)
            else:
                return 0
        except OSError:
            return 0
    try:
        if a.ensure and not a.force and not a.dry:
            st = jl(state, {}) or {}
            if st.get("pushed"):
                return 0   # 已经发过：fage 后触发 / 09:00 兜底 / 手工重跑都静默跳过
        r = build(day)
        out = LIVE / day / "premarket_focus.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        (LIVE / day / "premarket_focus.md").write_text(r["text"], encoding="utf-8")
        if not a.dry:
            try:
                sys.path.insert(0, str(ROOT / "scripts"))
                from ontology import ledger as DL
                codes = [x.get("code") for k in ("right", "left", "t1", "t0") for x in (r.get(k) or []) if x.get("code")]
                now = dt.datetime.now().isoformat(timespec="seconds")
                ff = DL.put_fact(fact_id=f"focus:{day}", kind="focus", subject=",".join(codes), predicate="focus",
                                 object=(r.get("text") or "")[:1000], recorded_at=now, valid_from=f"{day}T09:00:00",
                                 source_id="premarket_focus", evidence=(r.get("text") or "")[:1000])
                DL.log_decision(decision_id=f"focus:{day}", trace_id=f"focus:{day}", planned_at=now,
                                scheduled_for=f"{day}T09:00:00", triggered_at=now, decision_at=now,
                                world_at=f"{day}T09:00:00", skill="focus",
                                regime="weak" if r.get("weak") else "normal", scope=",".join(codes),
                                action="focus", stance=(r.get("text") or "")[:500],
                                inputs=[{"fact_id": ff["fact_id"], "role": "evidence"}])
            except Exception as e:   # noqa: BLE001
                print(f"[ledger] focus skip: {type(e).__name__}: {e}", file=sys.stderr)
        print(r["text"])
        if a.push and not a.dry:
            import wx_send
            ret = wx_send.send(r["text"], src=a.source, raw=True, wait=120, force=True)
            if ret in ("ok", "dup"):
                state.write_text(json.dumps({"pushed": True, "at": dt.datetime.now().isoformat(timespec="seconds"),
                                             "source": a.source, "date": day}, ensure_ascii=False, indent=1), encoding="utf-8")
            print(ret)
        return 0
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
