# -*- coding: utf-8 -*-
"""forecast_fage.py — 发哥盘前推演 → forecast_ledger（11/2 TODO：预测账本接其他来源）。

只接可机械核销的方向类：指数走强/走弱、情绪退潮/修复；点位/阵营/策略等不机械核销的不硬接。
方向来源=同日目录的 forecast.json(盘前蒸馏时写, 事前无泄漏); 没有就不记, 不从推演原文猜(实测会反)。
issued_at = 公众号文章发布时刻(meta.json)，horizon=1(当日)，晚收盘后核销。
核销口径：指数=当日上证收 vs 前收；情绪=当日涨停/跌停家数 vs 前一交易日(mood.jsonl)。
基线 = 前一交易日同口径是否也发生(同昨)；prev_hit 字段沿用该基线。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/utils/lib/forecast_fage.py --date 2026-11-02
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import forecast_ledger as FL  # noqa: E402


def meta(day):
    f = ROOT / "downloads" / "wechat" / "fage" / day / "meta.json"
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, ""
    issued = m.get("createTime") or m.get("publish_time") or m.get("time") or ""
    if isinstance(issued, (int, float)):
        issued = dt.datetime.fromtimestamp(issued).isoformat(timespec="seconds")
    return str(issued), (ROOT / "downloads" / "wechat" / "fage" / day / "spec.md").read_text(encoding="utf-8")


LABEL = {"指数": {"走强": "指数走强", "走弱": "指数走弱"},
         "情绪": {"修复": "情绪修复", "退潮": "情绪退潮"}}


def labels(day):
    """盘前方向标签(蒸馏时写, 见 SKILL.md 入口①): {"指数": "走强|走弱|不确定", "情绪": "修复|退潮|不确定", "依据": "..."}"""
    f = ROOT / "downloads" / "wechat" / "fage" / day / "forecast.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def predictions(day, issued, spec):
    """只认 forecast.json 的事前标签; 没有=不猜。11/4 实测: 关键词从推演原文推方向会反
    (11/03 指数原文含两个"反弹"但结论是"反弹预期不能打高/还没跌到位"), 11/02/11/03 还各抽出一对
    互相矛盾的退潮+修复, 必有一条命中 → 命中率虚高。故废弃关键词抽取, 宁可零条。"""
    lb = labels(day)
    if not lb:
        return []
    out = []
    for dim, mapping in LABEL.items():
        v = lb.get(dim)
        if v in mapping:
            out.append((dim, "sh000001" if dim == "指数" else "mood", mapping[v], str(lb.get("依据") or "")))
    return out


def mood(day):
    f = ROOT / "downloads" / "market" / day / "mood.jsonl"
    try:
        rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return None
    return rows[-1] if rows else None


def _index_close(day):
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not f.exists():
        return None
    for l in f.open(encoding="utf-8", errors="replace"):
        r = json.loads(l)
        if r.get("symbol") == "sh000001":
            return float(r["close"]), float(r["preClose"])
    return None


def _mood_pair(day):
    """(当日, 前一交易日, 前一交易日日期); 缺任一侧返回 None"""
    prev_days = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if p.name < day and (p / "mood.jsonl").exists())
    if not prev_days:
        return None
    m, pm = mood(day), mood(prev_days[-1])
    return (m, pm, prev_days[-1]) if m and pm else None


def _mood_happened(cur, prev, predicted):
    zt, dt_, pzt, pdt = float(cur.get("zt") or 0), float(cur.get("dt") or 0), float(prev.get("zt") or 0), float(prev.get("dt") or 0)
    if predicted == "情绪退潮":
        return zt < pzt or dt_ > pdt
    return zt > pzt and dt_ <= pdt


def actual(day, kind, predicted):
    """→ (实际描述, 当日是否发生, 前一交易日同方向是否也发生=persistence 基线)"""
    if kind == "指数":
        cur = _index_close(day)
        if cur is None:
            return None, None, None
        close, prev = cur
        happened = close < prev if predicted == "指数走弱" else close > prev
        prev_hit = None
        earlier = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if p.name < day and (p / "kline_day.jsonl").exists())
        pcur = _index_close(earlier[-1]) if earlier else None
        if pcur is not None:
            pc, pp = pcur
            prev_hit = (pc < pp) if predicted == "指数走弱" else (pc > pp)
        return ("跌" if close < prev else "涨") + f"({close:.2f} vs 前收 {prev:.2f})", happened, prev_hit
    got = _mood_pair(day)
    if not got:
        return None, None, None
    m, pm, prev_day = got
    zt, dt_, pzt, pdt = float(m.get("zt") or 0), float(m.get("dt") or 0), float(pm.get("zt") or 0), float(pm.get("dt") or 0)
    prev_hit = None
    got2 = _mood_pair(prev_day)   # 前一交易日同口径: 同一方向前一天是否也成立
    if got2:
        prev_hit = _mood_happened(got2[0], got2[1], predicted)
    return (f"涨停 {zt:.0f} vs 前 {pzt:.0f} / 跌停 {dt_:.0f} vs 前 {pdt:.0f}",
            _mood_happened(m, pm, predicted), prev_hit)


# ---------- 提到的票(A+B 口径, 11/4 用户批) ----------
STOCK_RE = re.compile(r"^【提到的票】(.+?)\((\d{6})\)\s*(正向|反向|情绪标的|中性)\s*[:：]")
BEAR_WORDS = ("不看好", "回避", "别碰", "退潮")   # 情绪标的只在这些看空表述下才机械核销(A+B 的 B)


def _market_days(day):
    return sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if p.name < day and (p / "kline_day.jsonl").exists())


def _symbol(code):
    return ("sh" if code[0] == "6" else "sz" if code[0] in "03" else "bj") + code


def _bar(day, code):
    if not day:
        return None
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not f.exists():
        return None
    sym = _symbol(code)
    for l in f.open(encoding="utf-8", errors="replace"):
        r = json.loads(l)
        if r.get("symbol") == sym:
            return r
    return None


def _index_pct(day):
    cur = _index_close(day)
    if not cur or not cur[1]:
        return None
    return (cur[0] / cur[1] - 1) * 100


def stock_predictions(spec):
    """【提到的票】→ (名称, 代码, 方向, 原话); 中性不收"""
    out = []
    for line in spec.splitlines():
        m = STOCK_RE.match(line.strip())
        if m and m.group(3) != "中性":
            out.append((m.group(1).strip(), m.group(2), m.group(3), line.strip()))
    return out


def _limit_flags(bar):
    if not bar or bar.get("limitUp") is None:
        return False, False
    cl, hi, lu = float(bar["close"]), float(bar["high"]), float(bar["limitUp"])
    zt = cl >= lu - 1e-6
    return zt, (hi >= lu - 1e-6 and not zt)   # (涨停, 炸板)


def settle_stocks(c, day, issued, spec):
    """A=正向/反向按当日涨跌 vs 上证; B=情绪标的按 断板/炸板/跌>5%(仅原话含看空表述时判)
    基线一律比大盘同向(大盘也涨/跌 ⇒ 命中不值钱)"""
    bench = _index_pct(day)
    prev_day = (_market_days(day) or [None])[-1]
    n = settled = 0
    for name, code, direction, raw in stock_predictions(spec):
        if direction == "情绪标的" and not any(w in raw for w in BEAR_WORDS):
            print(f"  跳过 {name}({code}) 情绪标的: 原话无明确看空, 机械口径不判")
            continue
        kind = "票" + direction
        predicted = {"正向": "跑赢且收涨", "反向": "收跌或明显跑输", "情绪标的": "看空(断板/炸板/跌>5%)"}[direction]
        dedupe = f"fage|{kind}|{code}|{predicted}|{day}|{issued}"
        FL.put(c, source="fage", kind=kind, code=code, issued_at=issued, available_at=issued, horizon=1,
               predicted=predicted, context=f"盘前:{day}:{name}", dedupe=dedupe)
        n += 1
        bar = _bar(day, code)
        if not bar or bench is None or not float(bar.get("preClose") or 0):
            print(f"  [{kind}] {name}({code}) 已记录, 行情未到待核销")
            continue
        cl, pc = float(bar["close"]), float(bar["preClose"])
        r = (cl / pc - 1) * 100
        zt, zhaban = _limit_flags(bar)
        pzt, _ = _limit_flags(_bar(prev_day, code))
        duanban = pzt and not zt
        if direction == "正向":
            hit, base, act = (r > 0 and r > bench), bench > 0, f"{r:+.2f}% vs 上证 {bench:+.2f}%"
        elif direction == "反向":
            hit, base, act = (r < 0 or r < bench - 3), bench < 0, f"{r:+.2f}% vs 上证 {bench:+.2f}%"
        else:
            hit = duanban or zhaban or r <= -5
            base = bench < 0
            act = f"{r:+.2f}%{' 断板' if duanban else ''}{' 炸板' if zhaban else ''}{' 涨停' if zt else ''} vs 上证 {bench:+.2f}%"
        FL.settle(c, dedupe, act, hit, base, prev_hit=base)
        settled += 1
        print(f"  [{kind}] {name}({code}) {predicted} → {act} hit={hit}")
    return n, settled


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    issued, spec = meta(a.date)
    if not spec:
        print("当日无发哥推演")
        return 0
    issued = issued or f"{a.date}T08:00:00"
    c = FL.db()
    n = settled = 0
    for kind, code, predicted, body in predictions(a.date, issued, spec):
        dedupe = f"fage|{kind}|{predicted}|{a.date}|{issued}"
        tgt = (f"{a.date}|close_ge|0" if predicted == "指数走强" else
               f"{a.date}|close_le|0" if predicted == "指数走弱" else None)
        FL.put(c, source="fage", kind=kind, code=code, issued_at=issued, available_at=issued, target=tgt,
               horizon=1, predicted=predicted, context=f"盘前:{a.date}", dedupe=dedupe)
        act, hit, prev_hit = actual(a.date, kind, predicted)
        if act is not None:
            FL.settle(c, dedupe, act, hit, prev_hit if prev_hit is not None else False, prev_hit=prev_hit)
            settled += 1
        n += 1
        print(f"{kind} {predicted} → {act} hit={hit} 同昨={prev_hit}")
    sn, ss = settle_stocks(c, a.date, issued, spec)
    c.commit()
    FL.write_summary(c)
    c.close()
    if not n and not sn:
        print("无事前标签且无可机械判定的票, 跳过")
    else:
        print(f"指数/情绪 {n} 条(核销 {settled}) + 提到的票 {sn} 条(核销 {ss}) 入 forecast_ledger; 行情未到=待收盘后再跑")
    return 0


if __name__ == "__main__":
    sys.exit(main())
