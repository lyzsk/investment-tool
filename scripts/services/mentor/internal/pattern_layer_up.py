# -*- coding: utf-8 -*-
"""pattern_layer_up.py — UP 型(桃哥/卢本圆)形态层: 买卖点 + 行情库自算基础形态 → 次日收益(11/4 用户批, 零 token)

UP 型样本来自 B站视频(口述/画面), 价格常被误读, 但 date+code+side 可靠。
本脚本不依赖买入价, 用行情库自算当日形态: 20日位置/量比/开盘涨幅/昨日涨停, 结果=次日收盘/当日收盘-1。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/mentor/internal/pattern_layer_up.py --up taoge [--up lubenyuan]
"""
import argparse
import json
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "results" / "mentor_context"


HIST = ROOT / "downloads" / "market" / "history" / "kline_day"
MKT = ROOT / "downloads" / "market"
_CACHE = {}


def _limit_rate(code):
    return 30 if code[0] in ("8", "4") or code.startswith("920") else 20 if code[:2] in ("30", "68") else 10


def _is_zt(code, row):
    pc = row.get("preClose")
    return bool(pc and row.get("close") and float(row["close"]) >= float(pc) * (1 + _limit_rate(code) / 100) * 0.997)


def load_all():
    """{code: [(date,o,h,l,c,preClose,volume)]}；history 2018+ + 每日目录（10/09 后覆盖）"""
    if _CACHE:
        return _CACHE
    raw = {}
    for f in HIST.glob("*.jsonl"):
        sym = f.stem
        code = sym[2:]
        if not (code[:3] in ("600", "601", "603", "605", "688", "000", "001", "002", "003", "300", "301")
                or code[:1] in ("8", "4") or code.startswith("920")):
            continue
        d = raw.setdefault(code, {})
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            o, h, l_, c, pc = r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("preClose")
            if None in (o, h, l_, c, pc):
                continue
            d[str(r.get("tradeDate"))] = (float(o), float(h), float(l_), float(c), float(pc), float(r.get("volume") or 0))
    for f in sorted(MKT.glob("20*/kline_day.jsonl")):
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            sym = str(r.get("symbol") or "")
            code = sym[2:]
            if not (code[:3] in ("600", "601", "603", "605", "688", "000", "001", "002", "003", "300", "301")
                    or code[:1] in ("8", "4") or code.startswith("920")):
                continue
            o, h, l_, c, pc = r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("preClose")
            if None in (o, h, l_, c, pc):
                continue
            raw.setdefault(code, {})[f.parent.name] = (float(o), float(h), float(l_), float(c), float(pc), float(r.get("volume") or 0))
    _CACHE.update({c: sorted(v.items()) for c, v in raw.items()})
    return _CACHE


def shape(day, code):
    """当日形态: 20日位置/量比/开盘涨幅/昨日涨停（用 history 全量日线，不再只看 10/09 后的目录）"""
    ser = load_all().get(code) or []
    idx = next((i for i, (d, _) in enumerate(ser) if d == day), None)
    if idx is None or idx < 20:
        return None
    d0, (o, h, l_, c, pc, v) = ser[idx]
    prev20 = ser[idx - 20:idx]
    hi = max(x[1][1] for x in prev20)
    lo = min(x[1][2] for x in prev20)
    pos = (c - lo) / (hi - lo) if hi > lo else 0.5
    vs = [x[1][5] for x in prev20 if x[1][5]]
    volr = v / (sum(vs) / len(vs)) if vs and sum(vs) else None
    open_pct = (o / pc - 1) if pc else None
    prev = ser[idx - 1][1] if idx >= 1 else None
    zt_prev = bool(prev and _is_zt(code, {"close": prev[3], "preClose": prev[4]}))
    return {"pos20": pos, "volr": volr, "open_pct": open_pct, "zt_prev": zt_prev, "close": c}


def next_ret(day, code):
    """次日收盘 / 当日收盘 - 1"""
    ser = load_all().get(code) or []
    idx = next((i for i, (d, _) in enumerate(ser) if d == day), None)
    if idx is None or idx + 1 >= len(ser):
        return None
    nxt = ser[idx + 1][1]
    return nxt[3] / nxt[4] - 1 if nxt[4] else None


def pos_b(p):
    return "未知" if p is None else ("低位<0.3" if p < 0.3 else "中位0.3~0.7" if p < 0.7 else "高位>0.7")


def volr_b(v):
    return "未知" if v is None else ("缩量<0.8" if v < 0.8 else "正常0.8~1.5" if v < 1.5 else "放量>1.5")


def open_b(o):
    return "未知" if o is None else ("高开>3%" if o > 0.03 else "平开-3~3%" if o > -0.03 else "低开<-3%")


def analyze(up):
    f = ROOT / "skills" / f"{up}-skill" / "persona" / "samples.jsonl"
    if not f.exists():
        return None
    rows = [json.loads(l) for l in f.open(encoding="utf-8", errors="replace") if l.strip()]
    buys = [r for r in rows if r.get("side") == "BUY" and r.get("code")]
    recs = []
    for r in buys:
        d, c = str(r["date"]), str(r["code"])
        sh = shape(d, c)
        nr = next_ret(d, c)
        if sh and nr is not None:
            recs.append((sh, nr))
    L = [f"# {up} 形态层(UP型: 买卖点 + 行情库自算形态, 结果=次日收盘/当日收盘-1)", ""]
    L.append(f"- BUY 样本 {len(buys)} 条, 可算形态 {len(recs)} 条(价格不可靠, 用当日收盘近似)")
    L.append("")
    dims = [("20日位置", lambda s: pos_b(s["pos20"]), ["低位<0.3", "中位0.3~0.7", "高位>0.7"]),
            ("量比", lambda s: volr_b(s["volr"]), ["缩量<0.8", "正常0.8~1.5", "放量>1.5"]),
            ("开盘涨幅", lambda s: open_b(s["open_pct"]), ["高开>3%", "平开-3~3%", "低开<-3%"]),
            ("昨日涨停", lambda s: "昨日涨停" if s["zt_prev"] else "昨日未涨停", ["昨日涨停", "昨日未涨停"])]
    for name, fn, buckets in dims:
        L.append(f"### {name}")
        L.append("")
        L.append("| 形态 | n | 次日中位 | 次日均值 | 次日胜率 |")
        L.append("|---|---:|---:|---:|---:|")
        for k in buckets:
            xs = [nr * 100 for sh, nr in recs if fn(sh) == k]
            if len(xs) >= 5:
                L.append(f"| {k} | {len(xs)} | {st.median(xs):+.2f}% | {sum(xs)/len(xs):+.2f}% | {sum(1 for x in xs if x>0)/len(xs)*100:.0f}% |")
        L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--up", action="append", required=True)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for u in a.up:
        md = analyze(u)
        if not md:
            print(f"{u}: 无 samples.jsonl, 跳过")
            continue
        f = OUT / f"pattern_{u}.md"
        f.write_text(md + "\n", encoding="utf-8")
        print(f"{u}: → {f}")


if __name__ == "__main__":
    main()
