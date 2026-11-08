# -*- coding: utf-8 -*-
"""up_situation_build.py — UP 画面 BS 样本分级与 as-of 情境（11/7 用户批；零 token）

边界：
- 日观点 / 口述操作 / 持仓高亮只按天，不给视频发布时间配分钟行情；
- 只有画面 BS 且能确认真实交易窗口，才重建 stock/market/theme 的 as-of 情境；
- vision 的 t 是视频播放秒，不是交易时间；价格对不上日线或多个分钟都成立就保留 unknown。

输入：已有 results/bilibili/<mid>/<YYYY.MM.DD>/*.vision.json + md 样本 + 行情文件。
输出：skills/<up>-skill/persona/samples.jsonl（合并日观点与去重后的 BS 样本）
      skills/<up>-skill/persona/up_quality.json（分级/可定位率报告）
"""
import argparse
import collections
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
                str(ROOT / "scripts" / "ontology" / "knowledge")]
import world_snapshot as WS  # noqa: E402
import dimensions as DM  # noqa: E402

MID = {"taoge": "625315686", "qushitiange": "1372241958", "lubenyuan": "550494308"}
MARK = re.compile(r"([BS])\s*(?:点|标记)")
NUMBER = re.compile(r"(?<![\d:])(\d+(?:\.\d+)?)(?:\s*[-~—]\s*(\d+(?:\.\d+)?))?")
TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?")
_DAY_CACHE = {}


def trade_days():
    """完整交易日历用日线库；本地文件只覆盖近期，不能把 2025 的视频样本全丢掉。"""
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "quotes"))
        from kline_db import db
        c = db()
        try:
            cur = c.cursor()
            cur.execute("select distinct trade_date from kline_day where is_deleted=0 and symbol='sh000001' order by trade_date")
            out = [str(r[0]) for r in cur.fetchall()]
            if out:
                return out
        finally:
            c.close()
    except Exception:
        pass
    return sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if (p / "kline_day.jsonl").exists())


def day_map(day):
    """优先当日文件；老日期只读 MySQL kline_day，不因此丢历史样本。"""
    if day in _DAY_CACHE:
        return _DAY_CACHE[day]
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    out = {}
    if f.exists():
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
                out[str(r.get("symbol") or "")[-6:]] = r
            except ValueError:
                pass
    else:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "quotes"))
            from kline_db import db
            c = db()
            try:
                cur = c.cursor()
                cur.execute("select symbol,trade_date,open,high,low,close,pre_close from kline_day where is_deleted=0 and trade_date=%s", (day,))
                for sym, d, o, h, lo, cl, pc in cur.fetchall():
                    out[str(sym)[-6:]] = {"symbol": sym, "tradeDate": str(d),
                                          "open": float(o) if o is not None else None,
                                          "high": float(h) if h is not None else None,
                                          "low": float(lo) if lo is not None else None,
                                          "close": float(cl) if cl is not None else None,
                                          "preClose": float(pc) if pc is not None else None}
            finally:
                c.close()
        except Exception:
            out = {}
    _DAY_CACHE[day] = out
    return out


def name_map():
    try:
        d = json.loads((ROOT / "scripts" / "models" / "stock_dict.json").read_text(encoding="utf-8"))
        return {k: str(v)[-6:] for k, v in d.items()}
    except (OSError, ValueError):
        return {}


def published_day(path):
    try:
        return dt.date(*map(int, Path(path).parent.name.split("."))).isoformat()
    except (TypeError, ValueError):
        return ""


def event_day_for(pub, days):
    if pub in days:
        return pub
    prev = [d for d in days if d < pub]
    return prev[-1] if prev else ""


def explicit_time(text):
    text = str(text or "")
    # “09:40-09:50 / 11:00~11:30”是窗口，不是某一分钟；不能拿起点冒充精确时间。
    if re.search(r"\d{1,2}:\d{2}(?::\d{2})?\s*[-~—]\s*\d{1,2}:\d{2}", text):
        return None
    m = TIME.search(text)
    if not m:
        return None
    hm = f"{int(m.group(1)):02d}:{m.group(2)}"
    if not ("09:15" <= hm <= "15:00"):
        return None
    return hm + (f":{m.group(3)}" if m.group(3) else ":00")


def minute_candidates(day, code, px):
    sym = ("sh" if str(code).startswith(("6", "5", "11")) else "sz") + str(code)
    bars = WS._minute_index(day).get(sym) or []
    if not bars:
        return []
    return [r for r in bars if float(r.get("low") or 0) - 1e-9 <= px <= float(r.get("high") or 0) + 1e-9]


def locate(day, code, px, desc, days):
    """返回 event_day/event_at/precision/grade/price_check。多个分钟命中绝不猜。"""
    bar = day_map(day).get(code) or {}
    try:
        hi, lo = float(bar.get("high")), float(bar.get("low"))
        in_day = lo * 0.99 <= px <= hi * 1.01
    except (TypeError, ValueError):
        in_day = False
    actual_day, check = day, "ok" if in_day else "mismatch"
    if not in_day:
        i = days.index(day) if day in days else len(days)
        hit = []
        for d0 in days[max(0, i - 5):i]:
            b = day_map(d0).get(code) or {}
            try:
                if float(b["low"]) * 0.99 <= px <= float(b["high"]) * 1.01:
                    hit.append(d0)
            except (KeyError, TypeError, ValueError):
                continue
        if len(hit) == 1:
            actual_day, check = hit[-1], "previous_day_inferred"
        else:
            return day, None, "unknown", "C", check
    t = explicit_time(desc)
    if t:
        return actual_day, f"{actual_day}T{t}", "explicit_second" if len(t) == 8 and t[6:8] != "00" else "explicit_minute", "A", check
    cand = minute_candidates(actual_day, code, px)
    if len(cand) == 1:
        return actual_day, str(cand[0].get("barTime")), "inferred_minute", "B", check
    return actual_day, None, "unknown", "C", check


def outcome_for(day, code, days):
    today = day_map(day).get(code) or {}
    i = days.index(day) if day in days else -1
    nd = days[i + 1] if 0 <= i < len(days) - 1 else None
    nxt = day_map(nd).get(code) if nd else None
    next_doc = {"date": nd, **{k: nxt.get(k) for k in ("open", "high", "low", "close")}} if nxt else {}
    return {"day": {k: today.get(k) for k in ("open", "high", "low", "close", "preClose")} if today else {},
            "next": next_doc, "available_at": f"{nd}T15:39:00" if nd else f"{day}T15:39:00"}


def situation_for(day, at, code, bs_px):
    """只为已定位的画面 BS 生成；不读 chain，不拿 outcome 当情境。"""
    w = WS.snapshot(day, at[11:19], code, knowledge={}, persist=False, include_book=False)
    now = w.get("now") or {}
    mi = now.get("minute") or {}
    mc = now.get("market_context") or {}
    mood = ((now.get("mood") or {}).get("value")) or {}
    bars = mi.get("bars") or []
    hi, lo = mi.get("high"), mi.get("low")
    vwap = mi.get("avg")
    quality = ("full" if bars and mc.get("quality") == "live" and mood else
               "minute_panel" if bars and mc.get("quality") == "live" else "minute_only" if bars else "daily_only")
    return {"as_of": at, "px": bs_px, "exec_px": bs_px,
            "vwap": vwap, "day_high_so_far": hi, "day_low_so_far": lo,
            "pos": round((bs_px - lo) / (hi - lo) * 100) if (bs_px and hi and lo and hi > lo) else None,
            "stock_context": {"px": bs_px, "vwap": vwap, "day_high_so_far": hi, "day_low_so_far": lo,
                              "minute_bars": bars, "last_bar": mi.get("last_bar"), "source": mi.get("source")},
            "market_context": mc,
            "mood": {k: mood.get(k) for k in ("zt", "dt", "rise", "fall", "avg")},
            "themes": {"t": (now.get("themes") or {}).get("t"),
                       "top_exact": ((now.get("themes") or {}).get("top_exact") or {}).get("theme"),
                       "top_concept": ((now.get("themes") or {}).get("top_concept") or {}).get("concept")},
            "quality": quality,
            "provenance": {"minute_bar": mi.get("last_bar"), "mood_t": (now.get("mood") or {}).get("t"),
                           "market_context_t": mc.get("t")}}


def _number_or_range(text):
    """取 B/S 片段里的第一个价格或价格区间；排除时间/百分比/日期数字。"""
    for m in NUMBER.finditer(str(text or "")):
        end = m.end()
        tail = str(text or "")[end:end + 2]
        if tail.startswith(":") or tail.startswith("%") or tail.startswith(("年", "月", "日")):
            continue
        try:
            a = float(m.group(1))
            b = float(m.group(2)) if m.group(2) else a
        except (TypeError, ValueError):
            continue
        if a <= 0 or b <= 0:
            continue
        return round((a + b) / 2, 4), min(a, b), max(a, b), bool(m.group(2))
    return None


def parse_marks(desc):
    """支持 VLM 的多种中文描述：B点/B标记，价格区间；每个 B/S 只看自己的片段。"""
    text = str(desc or "")
    marks = list(MARK.finditer(text))
    out = []
    for i, m in enumerate(marks):
        seg = text[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(text))][:120]
        got = _number_or_range(seg)
        if not got:
            continue
        px, lo, hi, is_range = got
        out.append({"side": "BUY" if m.group(1) == "B" else "SELL", "price": px,
                    "price_low": lo, "price_high": hi, "price_is_range": is_range,
                    "time_text": seg, "segment": seg})
    return out


def raw_bs(up):
    base = ROOT / "results" / "bilibili" / MID[up]
    if not base.exists():
        return []
    out = []
    for f in sorted(base.glob("*/*.vision.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pub = published_day(f)
        for r in (doc.get("pages") or {}).get("BS买卖点") or []:
            desc = str(r.get("描述") or "")
            for mark in parse_marks(desc):
                out.append({"published_day": pub, "bvid": str(doc.get("bvid") or f.name.split(".")[0]),
                            "video_t": r.get("t"), "name": str(r.get("股票") or "").strip(),
                            "page": r.get("页面"), "side": mark["side"],
                            "price": mark["price"], "price_low": mark["price_low"], "price_high": mark["price_high"],
                            "price_is_range": mark["price_is_range"], "time_text": mark["time_text"],
                            "description": desc})
    return out


def build(up, write=True):
    nm = name_map()
    days = trade_days()
    raw = raw_bs(up)
    grouped = collections.defaultdict(list)
    dropped = 0
    for r in raw:
        code = nm.get(r["name"])
        if not code:
            dropped += 1
            continue
        r["code"] = code
        grouped[(r["published_day"], code, r["side"], r["price"])].append(r)
    rows = []
    for (pub, code, side, px), frames in sorted(grouped.items()):
        eday = event_day_for(pub, days)
        if not eday:
            continue
        desc = frames[0]["description"]
        time_text = frames[0].get("time_text") or desc
        eday, at, precision, grade, check = locate(eday, code, px, time_text, days)
        dims, dims_asof = DM.unknown(), "unavailable"
        if at:
            try:
                dims, _ = DM.build(eday, code, at=at[11:19])
                dims_asof = at
            except Exception:
                pass
        oc = outcome_for(eday, code, days)
        sit = situation_for(eday, at, code, px) if at else None
        rows.append({"up": up, "kind": "frame_bs", "type": "画面BS样本",
                     "date": pub, "published_day": pub, "event_day": eday,
                     "code": code, "name": frames[0]["name"], "side": side, "bs_price": px,
                     "text": desc, "event_at": at, "time_precision": precision,
                     "evidence_grade": grade, "price_check": check,
                     "evidence_group": f"{pub}|{eday}|{code}|{side}|{px}",
                     "frame_evidence": [{"bvid": x["bvid"], "video_t": x["video_t"], "page": x["page"]} for x in frames[:8]],
                     "frame_descriptions": list(dict.fromkeys(x["description"] for x in frames))[:4],
                     "price_is_range": bool(frames[0].get("price_is_range")),
                     "dimensions": dims, "dimensions_as_of": dims_asof,
                     "situation": sit, "outcome": oc, "next": oc["next"]})
    f = ROOT / "skills" / f"{up}-skill" / "persona" / "samples.jsonl"
    old = []
    if f.exists():
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("kind") != "frame_bs":
                old.append(r)
    allrows = old + rows
    if write:
        f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in allrows), encoding="utf-8")
    report = {"up": up, "day_view_and_other": len(old), "raw_bs_marks": len(raw), "invalid_name": dropped,
              "bs_samples": len(rows), "evidence_grade": dict(collections.Counter(r["evidence_grade"] for r in rows)),
              "time_precision": dict(collections.Counter(r["time_precision"] for r in rows)),
              "price_check": dict(collections.Counter(r["price_check"] for r in rows)),
              "situation_quality": dict(collections.Counter((r.get("situation") or {}).get("quality", "none") for r in rows)),
              "asof_cards": sum(1 for r in rows if r.get("situation")),
              "asof_ratio": round(sum(1 for r in rows if r.get("situation")) / len(rows), 4) if rows else 0,
              "note": "video_t 是视频播放秒，不是交易时间；只有 A/B 级且交易窗口唯一的 BS 才生成 as-of 卡"}
    if write:
        (f.parent / "up_quality.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report, allrows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--up", default="taoge")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    report, _ = build(a.up, write=not a.dry)
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
