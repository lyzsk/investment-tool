# -*- coding: utf-8 -*-
"""s4a_context.py — S4a 炸板信号按情境拆分（2026-11-04；零 token，只读历史）

数据：
- results/_live/<D>/signals.jsonl 里的 S4a 事件（10/26~11/03 有日志）
- downloads/market/<D>/kline_day.jsonl / MySQL kline_day（下一交易日结果）
- md/<季>/<D>.md 的 `### 题材` 表（题材名 + 家数）
口径：信号价买入，下一交易日最高摸到 +3% 算命中；下一交易日收盘相对信号价的收益；同票同日只取第一条 S4a。
不偷看：结果只用下一交易日；当前日只用于分组。
"""
import json
import re
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "internal"), str(ROOT / "scripts" / "utils" / "lib")]
import stock_character as SC  # noqa: E402

MKT = ROOT / "downloads" / "market"
OUT = ROOT / "results" / "_live" / "s4a_context.json"


def _md(day):
    for f in sorted((ROOT / "md").glob(f"*/{day}.md")):
        return f
    return None


def _theme_map(day):
    p = _md(day)
    if not p:
        return {}, {}
    text = p.read_text(encoding="utf-8", errors="replace")
    m, counts = defaultdict(set), Counter()
    theme = None
    for line in text.splitlines():
        if line.startswith("### "):
            theme = line[4:].strip()
            continue
        if not theme or not line.startswith("|") or re.match(r"^\|\s*-+", line):
            continue
        codes = re.findall(r"(?<!\d)(\d{6})(?!\d)", line)
        if not codes:
            continue
        counts[theme] += 1
        for c in codes:
            m[c].add(theme)
    return {k: v for k, v in m.items()}, counts


def _zt(day):
    p = _md(day)
    if not p:
        return None
    text = p.read_text(encoding="utf-8", errors="replace")
    ms = re.findall(r"共\s*(\d+)\s*股涨停", text)
    return int(ms[-1]) if ms else None


def _next_day(day):
    ds = sorted(p.name for p in MKT.iterdir() if p.is_dir() and p.name[:2] == "20" and p.name > day and (p / "kline_day.jsonl").exists())
    return ds[0] if ds else None


def _next_bar(code, nd):
    for r in SC.bars(code, nd, 30):
        if r["d"] == nd:
            return r
    return None


def _height(code, day):
    bs = SC.bars(code, day, 80)
    idx = next((i for i, r in enumerate(bs) if r["d"] == day), None)
    if idx is None:
        return 1
    n, j = 0, idx - 1
    while j >= 0 and bs[j].get("up") and abs(bs[j]["close"] - bs[j]["up"]) < 0.005:
        n += 1
        j -= 1
    return n + 1


def _bucket_time(t):
    t = t[:5]
    return "09:30~10:00" if t < "10:00" else "10:00~11:30" if t < "11:30" else "13:00~14:00" if t < "14:00" else "14:00~15:00"


def _bucket_h(h):
    return "首板" if h <= 1 else "2~3板" if h <= 3 else "≥4板"


def _bucket_zt(n):
    if n is None:
        return "无数据"
    return "≥100" if n >= 100 else "60~100" if n >= 60 else "30~60" if n >= 30 else "<30"


def _q(xs, p):
    xs = sorted(xs)
    return xs[int(p * (len(xs) - 1))] if xs else None


def build():
    events = []
    for f in sorted((ROOT / "results" / "_live").glob("2026-*/signals.jsonl")):
        D = f.parent.name
        nd = _next_day(D)
        if not nd:
            continue
        seen = set()
        tm, cnt = _theme_map(D)
        zt = _zt(D)
        top = max(cnt.values()) if cnt else 0
        for line in f.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("sig") != "S4a" or r.get("code") in seen:
                continue
            seen.add(r["code"])
            code, px = r["code"], float(r.get("px") or 0)
            nb = _next_bar(code, nd)
            if not px or not nb:
                continue
            ths = tm.get(code) or set()
            role = "主线" if ths and max((cnt.get(t, 0) for t in ths), default=0) >= top else ("支线" if ths else "无题材")
            events.append({"D": D, "t": r.get("t", ""), "code": code, "name": r.get("name"), "px": px,
                           "time": _bucket_time(r.get("t", "")), "h": _bucket_h(_height(code, D)),
                           "theme": sorted(ths)[:2], "role": role, "zt": _bucket_zt(zt),
                           "next_high": (nb["high"] / px - 1) * 100, "next_close": (nb["close"] / px - 1) * 100,
                           "hit3": nb["high"] >= px * 1.03})
    # 分组：先单维，再组合；n<20 标样本不足
    groups = {}
    def add(key, rows):
        if not rows:
            return
        hs = [r["next_high"] for r in rows]
        cs = [r["next_close"] for r in rows]
        groups[key] = {"n": len(rows), "hit3": sum(r["hit3"] for r in rows) / len(rows),
                       "close_med": st.median(cs), "close_p10": _q(cs, .1), "close_p90": _q(cs, .9),
                       "high_med": st.median(hs), "small": len(rows) < 20}
    for dim in ("time", "h", "role", "zt"):
        for v in sorted({r[dim] for r in events}):
            add(f"{dim}={v}", [r for r in events if r[dim] == v])
    for a, b in (("time", "h"), ("h", "role"), ("time", "role")):
        for va in sorted({r[a] for r in events}):
            for vb in sorted({r[b] for r in events}):
                add(f"{a}={va} × {b}={vb}", [r for r in events if r[a] == va and r[b] == vb])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"built": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
                               "n_events": len(events), "events": events, "groups": groups}, ensure_ascii=False, indent=1), encoding="utf-8")
    return events, groups


def render(events, groups):
    L = [f"# S4a 情境拆分（{len(events)} 条去重事件；10/26~11/03 信号日志）", "",
         "口径：S4a 信号价买入；下一交易日最高摸到 +3% 算 hit；收盘相对信号价。n<20 标“样本不足”。", "",
         "## 单维", ""]
    for dim, lab in (("time", "时刻"), ("h", "板高"), ("role", "题材位置"), ("zt", "涨停家数")):
        L.append(f"### {lab}")
        for k, v in sorted(groups.items()):
            if k.startswith(dim + "=") and "×" not in k:
                L.append(f"- {k}: n={v['n']} hit3 {v['hit3']:.0%} · 收中位 {v['close_med']:+.2f}% · P10/P90 {v['close_p10']:+.1f}/{v['close_p90']:+.1f}% · 高收中位 {v['high_med']:+.2f}%{'' if not v['small'] else ' · 样本不足'}")
        L.append("")
    L += ["## 组合（n<20 只作线索）", ""]
    for k, v in sorted(groups.items()):
        if "×" in k:
            L.append(f"- {k}: n={v['n']} hit3 {v['hit3']:.0%} · 收中位 {v['close_med']:+.2f}% · P10/P90 {v['close_p10']:+.1f}/{v['close_p90']:+.1f}%{'' if not v['small'] else ' · 样本不足'}")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ev, gr = build()
    md = render(ev, gr)
    p = ROOT / "docs" / "review" / "s4a_context_20261104.md"
    p.write_text(md, encoding="utf-8")
    print(f"events={len(ev)} → {OUT.relative_to(ROOT)} / {p.relative_to(ROOT)}")
    print(md[:3000])
