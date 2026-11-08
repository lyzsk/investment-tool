# -*- coding: utf-8 -*-
"""available_at.py — 「当时能看到什么」的统一口径（11/6 TODO F；零 token，只读）

约定（以交易日 D 为例）：
  - 3 秒盘口 book_snap：盘中实时（写入即可见）
  - 集合竞价 call_auction_open：09:25:40 后可见；auction_live_open 盘中滚动
  - 分钟线 kline_minute：盘后 15:44 落盘（盘中只有 kline_minute_live）
  - 日线 kline_day / 情绪 mood：D 收盘后（15:00~15:39）
  - 拓扑 topology：D 次日 00:39 才重建（不能当 D 盘中已知）
  - 龙虎榜 lhb：D 18:00 后
  - md / 蒸馏：D 晚间
  - 次日结果（样本 next / ontology out）：D+1 收盘后才可见
查询规则：任何「预测/检索」只允许用 available_at <= 查询时刻 的数据；
没有时刻只有日期时，保守取查询日开盘前（D 00:00），即 D 当天及以后的结果一律不算已知。
"""
import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MKT = ROOT / "downloads" / "market"

STAGE_TIME = {
    "book_snap": "realtime",
    "call_auction_open": "09:25:40",
    "auction_live_open": "realtime",
    "kline_minute_live": "realtime",
    "kline_minute": "15:44",
    "kline_day": "15:39",
    "mood": "15:00",
    "topology": "next_day 00:39",
    "lhb": "18:00",
    "md": "evening",
}


def trade_days(start=None, end=None):
    out = []
    for p in MKT.glob("20*"):
        if p.is_dir() and (p / "kline_day.jsonl").exists():
            d = p.name
            if (not start or d >= start) and (not end or d <= end):
                out.append(d)
    return sorted(out)


def prev_day(day, n=1):
    ds = [d for d in trade_days(end=day) if d < day]
    return ds[-n] if len(ds) >= n else None


def sample_visible(sample, as_of_day):
    """样本的次日结果是否在 as_of_day 开盘前已知：next.date < as_of_day。
    没有 next.date 时退回 sample.date < as_of_day（比真实更保守）。"""
    sd = str(sample.get("date") or "")
    nd = str(((sample.get("next") or {}).get("date")) or "")
    if not sd or sd >= as_of_day:
        return False
    return (not nd) or nd < as_of_day


def event_visible(event_day, as_of_day):
    """事件本身（标签）在 as_of 开盘前已知：event_day < as_of_day。
    事件的 out（次日结果）由调用方用 as_of_day 再卡一层。"""
    return str(event_day) < as_of_day


def available_at(day, stage):
    """把采集阶段映射成 ISO 时刻（近似；没有文件时退回收盘后）。"""
    t = STAGE_TIME.get(stage, "15:39")
    if t == "realtime":
        return f"{day}T09:30:00"
    if t.startswith("next_day"):
        nd = trade_days(start=day)
        nxt = next((d for d in nd if d > day), None)
        return f"{nxt or day}T{t.split()[-1]}:00"
    return f"{day}T{t}:00"


def _selftest():
    assert not sample_visible({"date": "2026-11-05", "next": {"date": "2026-11-06"}}, "2026-11-06")
    assert sample_visible({"date": "2026-11-05", "next": {"date": "2026-11-06"}}, "2026-11-09")
    assert not sample_visible({"date": "2026-11-06", "next": {"date": "2026-11-09"}}, "2026-11-09")
    assert event_visible("2026-11-05", "2026-11-06") and not event_visible("2026-11-06", "2026-11-06")
    assert prev_day("2026-11-06") == "2026-11-05"
    print("available_at selftest ok")


if __name__ == "__main__":
    _selftest()
