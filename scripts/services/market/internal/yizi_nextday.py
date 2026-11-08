# -*- coding: utf-8 -*-
"""一字板次日全市场分层统计（U62，11/2 用户令）：零 token，只读行情库日线。

一字板 = open==high==low==close 且 close==limitUp（主板/创业/科创同用 limitUp 字段）。
次日：继续板（close==次日 limitUp）/ 冲高回落（high>open 且 close<=high*0.97）/ 其它。
分层：一字板是首板还是连板（前一交易日也涨停=连板）。
产物 docs/research/yizi_nextday.md；不写 market-skill 概率结论前给用户看。
"""
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"


def rows(day):
    f = MKT / day / "kline_day.jsonl"
    if not f.exists():
        return {}
    out = {}
    for l in f.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        c = str(r.get("symbol") or "")
        if not c or not r.get("close"):
            continue
        out[c] = r
    return out


def pct(a, b):
    return (a / b - 1) * 100 if b else None


def main():
    days = sorted(p.name for p in MKT.iterdir() if p.is_dir() and p.name[:2] == "20" and (p / "kline_day.jsonl").exists())
    buckets = defaultdict(list)
    for i, d in enumerate(days[:-1]):
        cur, nxt = rows(d), rows(days[i + 1])
        for sym, r in cur.items():
            try:
                o, h, lo, c, lu = float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r.get("limitUp") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            if not lu or not (o == h == lo == c == lu):
                continue
            prev = rows(days[i - 1]).get(sym) if i else None
            chain = bool(prev and prev.get("limitUp") and abs(float(prev["close"]) - float(prev["limitUp"])) < 1e-6)
            nr = nxt.get(sym)
            if not nr:
                continue
            no, nh, nc, nlu = float(nr["open"]), float(nr["high"]), float(nr["close"]), float(nr.get("limitUp") or 0)
            cont = bool(nlu and abs(nc - nlu) < 1e-6)
            fade = nh > no and nc <= nh * 0.97
            buckets["连板一字" if chain else "首板一字"].append({"d": d, "sym": sym, "cont": cont, "fade": fade,
                                                                "open_pct": pct(no, c), "close_pct": pct(nc, c), "hi_pct": pct(nh, c)})
    L = ["# 一字板次日全市场统计（U62，11/2）", "",
         "口径：一字板=开=高=低=收=涨停价；次日继续板=收=次日涨停价；冲高回落=次日高>开且收≤高×0.97；分层=前一交易日是否也涨停。", ""]
    for name, xs in buckets.items():
        if not xs:
            continue
        closes = [x["close_pct"] for x in xs]
        opens = [x["open_pct"] for x in xs]
        his = [x["hi_pct"] for x in xs]
        L += [f"## {name} n={len(xs)}", "",
              f"- 次日继续板 {sum(x['cont'] for x in xs)}/{len(xs)} = {sum(x['cont'] for x in xs)/len(xs):.1%}；冲高回落 {sum(x['fade'] for x in xs)}/{len(xs)} = {sum(x['fade'] for x in xs)/len(xs):.1%}",
              f"- 次日开盘相对一字板收盘：均 {statistics.fmean(opens):+.2f}% / 中位 {statistics.median(opens):+.2f}% / P10 {sorted(opens)[int(0.1*(len(opens)-1))]:+.2f}% / P90 {sorted(opens)[int(0.9*(len(opens)-1))]:+.2f}%",
              f"- 次日收盘：均 {statistics.fmean(closes):+.2f}% / 中位 {statistics.median(closes):+.2f}% / P10 {sorted(closes)[int(0.1*(len(closes)-1))]:+.2f}% / P90 {sorted(closes)[int(0.9*(len(closes)-1))]:+.2f}% / 最差 {min(closes):+.2f}% / 最好 {max(closes):+.2f}%",
              f"- 次日最高：均 {statistics.fmean(his):+.2f}% / 中位 {statistics.median(his):+.2f}% / P90 {sorted(his)[int(0.9*(len(his)-1))]:+.2f}%", ""]
    out = ROOT / "docs" / "research" / "yizi_nextday.md"
    out.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))
    print("→", out)


if __name__ == "__main__":
    main()
