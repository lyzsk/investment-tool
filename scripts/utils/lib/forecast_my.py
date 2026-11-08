# -*- coding: utf-8 -*-
"""forecast_my.py — "我的判断" → forecast_ledger（11/5 TODO 14；零 token）

判断从哪来：`results/_live/<日>/my_judgments.jsonl`（一行一条，我每次给事前判断时追加；没有就不记，不从聊天里猜）。
统一口径：issued_at（我什么时候说的）/ available_at（我依据的信息什么时候已可见，防未来函数）/
          target（"YYYY-MM-DD|指标|阈值"，如 "2026-11-06|high_ge|3.0"）。

指标（相对昨收，%）：
  high_ge  当日最高 ≥ 阈值      close_ge 收盘 ≥ 阈值
  close_le 收盘 ≤ 阈值          open_ge  开盘 ≥ 阈值
基线：
  market = 当天全市场满足同一指标/阈值的比例（同口径）
  prev   = 同一只票前一交易日是否满足（同昨）

行格式（JSONL）：
  {"issued_at":"2026-11-05T20:40:00","available_at":"2026-11-05T20:40:00",
   "kind":"next_day_high_ge","code":"002074","predicted":"次日最高≥+3%","prob":0.55,
   "context":"题材:固态电池","target":"2026-11-06|high_ge|3.0","baseline":"market"}

用法：
  python scripts/utils/lib/forecast_my.py --date 2026-11-05          # 入账 + 核销 ≤ 该日的待核销
  python scripts/utils/lib/forecast_my.py --date 2026-11-05 --only settle
  python scripts/utils/lib/forecast_my.py --test
"""
import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import forecast_ledger as FL  # noqa: E402

LIVE = ROOT / "results" / "_live"
SOURCE = "claude"
METRICS = {"high_ge", "close_ge", "close_le", "open_ge"}


def _bars(day):
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not f.exists():
        return {}
    out = {}
    for line in f.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        sym = str(r.get("symbol") or "")
        code = sym[-6:] if len(sym) >= 6 else str(r.get("code") or "")
        if code:
            out[code] = r
    return out


def _pct(bar, metric):
    pre = bar.get("preClose")
    if not pre:
        return None
    px = {"high_ge": bar.get("high"), "open_ge": bar.get("open"),
          "close_ge": bar.get("close"), "close_le": bar.get("close")}.get(metric)
    if px is None:
        return None
    return (float(px) / float(pre) - 1) * 100


def _hit(metric, pct, th):
    if pct is None:
        return None
    return pct <= th if metric == "close_le" else pct >= th


def _parse_target(t):
    parts = str(t or "").split("|")
    if len(parts) != 3 or parts[1] not in METRICS:
        return None
    try:
        return parts[0], parts[1], float(parts[2])
    except ValueError:
        return None


def _late(issued, available, target_day):
    """事后补写: 依据的信息在目标日 15:00 之后才可见 → 记 late，不进校准。"""
    cut = f"{target_day} 15:00:00"
    return str(available or issued or "") > cut


def record(c, path):
    if not path.exists():
        return 0
    n = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        tgt = _parse_target(r.get("target"))
        if not tgt:
            continue
        target_day = tgt[0]
        issued = r.get("issued_at") or dt.datetime.now().isoformat(timespec="seconds")
        available = r.get("available_at") or issued
        dedupe = r.get("dedupe") or "claude|%s|%s|%s|%s" % (r.get("target"), r.get("code"), r.get("kind"), issued)
        FL.put(c, source=SOURCE, kind=str(r.get("kind") or tgt[1]), code=str(r.get("code") or ""),
               issued_at=issued, available_at=available, target=r["target"],
               horizon=max(0, (dt.date.fromisoformat(target_day) - dt.date.fromisoformat(str(issued)[:10])).days),
               predicted=str(r.get("predicted") or ""), prob=r.get("prob"),
               context=str(r.get("context") or ""),
               late=_late(issued, available, target_day), dedupe=dedupe)
        n += 1
    return n


def _baseline_market(bars, metric, th):
    vals = [_pct(b, metric) for b in bars.values()]
    vals = [x for x in vals if x is not None]
    if not vals:
        return None
    return sum(_hit(metric, x, th) for x in vals) / len(vals)


def _baseline_prev(code, target_day, metric, th):
    days = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20??-??-??")
                  if p.name < target_day and (p / "kline_day.jsonl").exists())
    for d in reversed(days[-3:]):
        b = _bars(d).get(code)
        if b:
            return _hit(metric, _pct(b, metric), th)
    return None


def settle(c, day):
    rows = c.execute("select dedupe,code,target,issued_at,available_at from predictions "
                     "where source=? and hit is null and target is not null and target != ''", (SOURCE,)).fetchall()
    n = 0
    for dedupe, code, target, issued, available in rows:
        tgt = _parse_target(target)
        if not tgt or tgt[0] > day:
            continue
        target_day, metric, th = tgt
        bars = _bars(target_day)
        b = bars.get(str(code))
        if not b:
            continue
        pct = _pct(b, metric)
        hit = _hit(metric, pct, th)
        if hit is None:
            continue
        base = _baseline_market(bars, metric, th) if str(code) != "sh000001" else _baseline_prev(code, target_day, metric, th)
        FL.settle(c, dedupe, f"{target_day} {metric}>={th:g} 实际{pct:+.2f}%", hit, base)
        n += 1
    return n


def run(day, do_record=True, do_settle=True):
    c = FL.db()
    try:
        nr = record(c, LIVE / day / "my_judgments.jsonl") if do_record else 0
        ns = settle(c, day) if do_settle else 0
        c.commit()
    finally:
        c.close()
    return nr, ns


def selftest():
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    FL.OUT, FL.DB = tmp, tmp / "ledger.db"
    c = FL.db()
    path = tmp / "j.jsonl"
    path.write_text("\n".join([
        json.dumps({"issued_at": "2026-11-04T20:00:00", "available_at": "2026-11-04T20:00:00",
                    "kind": "next_day_high_ge", "code": "002074", "predicted": "次日最高≥+3%",
                    "prob": 0.55, "context": "测试", "target": "2026-11-05|high_ge|3.0", "baseline": "market"}, ensure_ascii=False),
        json.dumps({"issued_at": "2026-11-05T20:00:00", "available_at": "2026-11-05T20:00:00",
                    "kind": "late_test", "code": "002074", "predicted": "事后写",
                    "target": "2026-11-05|close_ge|0", "baseline": "market"}, ensure_ascii=False),
    ]), encoding="utf-8")
    n = record(c, path)
    assert n == 2, n
    late = c.execute("select late from predictions where kind='late_test'").fetchone()[0]
    assert late == 1, f"15:00 后写的判断应记 late: {late}"
    s = settle(c, "2026-11-05")
    assert s >= 1, s
    hit = c.execute("select hit,baseline_hit from predictions where kind='next_day_high_ge'").fetchone()
    assert hit[0] in (0, 1) and hit[1] is not None, hit
    c.close()
    print(f"FORECAST_MY SELFTEST PASS: record={n} settle={s} hit={hit}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--only", choices=["record", "settle"], default=None)
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.test:
        selftest()
        return
    nr, ns = run(a.date, do_record=a.only != "settle", do_settle=a.only != "record")
    print(f"我的判断 {a.date}: 入账 {nr} 条 / 核销 {ns} 条")


if __name__ == "__main__":
    main()
