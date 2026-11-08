# -*- coding: utf-8 -*-
"""context_odds.py — 聚焦卡的概率底座（2026-11-04 用户：要“看上去概率高”的结论，不能只叙述）

数据：downloads/ontology/ontology.db 的 day 事件（2025-01-02 ~ 最近入库日；截至 2026-10-30）
  tags: state(首板/二板/三板+/炸板/回调1..3/大涨) · board(10cm/20cm) · mkt · zt_n
  out: gap 次日开 / hi 次日最高 / lo 次日最低 / co 次日收 / c2 T+2 收（相对事件日收盘，%）
方法：按“今日状态 + 板制 + 涨停家数档”查历史同情境；样本不足逐级放宽，并显式报 n / 区间 / 截至日。
不偷看：只查 <= 当前日前已入库事件；11/3 的当前票不进样本。
"""
import json
import sqlite3
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DB = ROOT / "downloads" / "ontology" / "ontology.db"
_C = {}


def _con():
    if "c" not in _C:
        _C["c"] = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    return _C["c"]


def _zt_bucket(n):
    if n is None:
        return None
    if n >= 100:
        return "≥100"
    if n >= 60:
        return "60~100"
    if n >= 30:
        return "30~60"
    return "<30"


def _rows(state, board, zt, mkt=None, before=None):
    q = ("select tags,out from event where kind='day' and json_extract(tags,'$.state')=? "
         "and json_extract(tags,'$.board')=?")
    args = [state, board]
    if zt:
        q += " and json_extract(tags,'$.zt_n')=?"
        args.append(zt)
    if mkt:
        q += " and json_extract(tags,'$.mkt')=?"
        args.append(mkt)
    if before:   # 11/6 F: 只取查询日之前的事件，防未来函数
        q += " and d < ?"
        args.append(before)
    try:
        return [json.loads(o) for _, o in _con().execute(q, args) if o]
    except sqlite3.Error:
        return []


def _pct(xs, p):
    xs = sorted(xs)
    return xs[int(p * (len(xs) - 1))] if xs else None


def base(state, board, zt_n, mkt=None, before=None):
    """返回 dict；样本不足自动放宽 mkt → 全市场同状态/板制/涨停档。
    before=查询日（只用 d < 查询日的事件；查询日当天的事件和次日结果都不算已知）。"""
    zt = _zt_bucket(zt_n)
    scope = "同状态+同板制+同涨停档"
    rows = _rows(state, board, zt, mkt, before) if mkt else []
    if len(rows) < 80:
        rows = _rows(state, board, zt, before=before)
        scope = "同状态+同板制+同涨停档(不分指数)"
    if len(rows) < 80:
        rows = _rows(state, board, None, before=before)
        scope = "同状态+同板制(放宽涨停档)"
    co = [x.get("co") for x in rows if x.get("co") is not None]
    gap = [x.get("gap") for x in rows if x.get("gap") is not None]
    hi = [x.get("hi") for x in rows if x.get("hi") is not None]
    if not co:
        return {"n": 0, "text": f"{state}/{board}: 无样本"}
    win = sum(1 for x in co if x > 0) / len(co)
    return {"n": len(co), "scope": scope, "win": win, "med_co": st.median(co), "med_gap": st.median(gap),
            "hi_pos": sum(1 for x in hi if x > 0) / len(hi) if hi else None,
            "p10": _pct(co, .1), "p90": _pct(co, .9),
            "text": (f"{state}/{board} 同情境 n={len(co)}: 次日收红{win:.0%} · 收中位{st.median(co):+.2f}% · "
                     f"开中位{st.median(gap):+.2f}% · 盘中最高>0 {sum(1 for x in hi if x > 0) / len(hi):.0%} · "
                     f"P10/P90 {_pct(co, .1):+.1f}/{_pct(co, .9):+.1f}% · {scope} · 样本内·截至{before or '最近'}")}


def state_of(events, day):
    """用 stock_character 的 events 推今日状态：封住→首板/二板/三板+；炸板→炸板；断板→回调N。"""
    if not events:
        return None
    today = [e for e in events if e["d"] == day]
    if today:
        e = today[-1]
        if e["kind"] == "封住":
            b = e["board"]
            return "首板" if b <= 1 else "二板" if b == 2 else "三板+"
        return "炸板"
    # 今天没触板：找最近一次触板，按断板后天数给回调档（最多回调3）
    prev = [e for e in events if e["d"] < day]
    if not prev:
        return None
    last = prev[-1]
    # 交易日差用事件序列里的位置近似；events 只含触板日，拿不到普通交易日，保守用 1
    return "回调1"


def brief(events, day, board, zt_n, mkt=None):
    st_ = state_of(events, day)
    if not st_:
        return None
    return base(st_, board, zt_n, mkt, before=day)


if __name__ == "__main__":
    import sys
    for st_ in ("首板", "炸板", "回调1"):
        for b in ("10cm", "20cm"):
            print(st_, b, base(st_, b, 48, "上证≤−0.5/创业≤−0.5")["text"])
