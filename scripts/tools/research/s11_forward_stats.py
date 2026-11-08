# -*- coding: utf-8 -*-
"""s11_forward_stats.py — S11 触发后 30 分钟结果统计（2026-11-07；零 token，只读）

口径：
  S11 = 连续跨越 13 档 3 档（signals.py::_s11；档位定义 open_bins.bin13）。
  本脚本不改 S11，只统计：以 signals.jsonl 里的 S11 事件价 px 为基准，
  触发后 30 分钟内 +2% 与 -1% 谁先到；同时给窗口内最高/最低相对 px。
数据源：
  results/_live/<D>/signals.jsonl  （S11 事件，signals.py 从 3 秒盘口生成）
  downloads/market/<D>/book_snap.jsonl.gz （原始 3 秒盘口）
用法：
  scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/s11_forward_stats.py --from 2026-11-03 --to 2026-11-06
"""
import argparse
import collections
import datetime as dt
import gzip
import json
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def add_min(t, minutes):
    return (dt.datetime.strptime(t, "%H:%M:%S") + dt.timedelta(minutes=minutes)).strftime("%H:%M:%S")


def load_prices(day, codes):
    f = ROOT / "downloads" / "market" / day / "book_snap.jsonl.gz"
    if not f.exists():
        f = ROOT / "downloads" / "market" / day / "book_snap.jsonl"
        if not f.exists():
            return {}
        op = f.open(encoding="utf-8", errors="replace")
    else:
        op = gzip.open(f, "rt", encoding="utf-8", errors="replace")
    out = collections.defaultdict(list)
    with op:
        for line in op:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            c = str(r.get("s") or "")[-6:]
            if c in codes and r.get("p"):
                out[c].append((str(r.get("t") or ""), float(r["p"])))
    return out


def main():
    if hasattr(__import__("sys").stdout, "reconfigure"):
        __import__("sys").stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-11-03")
    ap.add_argument("--to", default="2026-11-06")
    ap.add_argument("--horizon", type=int, default=30)
    ap.add_argument("--target", type=float, default=2.0)
    ap.add_argument("--stop", type=float, default=1.0)
    a = ap.parse_args()
    days = sorted(p.name for p in (ROOT / "results" / "_live").glob("20*")
                  if a.start <= p.name <= a.to and (p / "signals.jsonl").exists())
    all_rows = []
    L = [f"# S11 触发后 {a.horizon} 分钟结果（{a.start}~{a.to}）", "",
         f"> 口径：S11 事件价 px；窗口内 +{a.target:g}% 与 -{a.stop:g}% 谁先到；同时给窗口最高/最低。零 token。",
         "> 数据：`results/_live/<D>/signals.jsonl` + `downloads/market/<D>/book_snap.jsonl.gz`。", "",
         "| 日期 | S11 事件 | 有盘口窗口 | +2% 先到 | -1% 先到 | 窗口最高中位 | 窗口最低中位 |",
         "|---|---:|---:|---:|---:|---:|---:|"]
    for day in days:
        ev = []
        for line in (ROOT / "results" / "_live" / day / "signals.jsonl").open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("sig") == "S11":
                ev.append(r)
        codes = {str(e.get("code")) for e in ev}
        prices = load_prices(day, codes)
        hit_t = hit_s = n = 0
        his, los = [], []
        for e in ev:
            c, t, px = str(e.get("code")), str(e.get("t") or ""), float(e.get("px") or 0)
            if not px or not t:
                continue
            end = add_min(t, a.horizon)
            win = [(tt, p) for tt, p in prices.get(c, []) if t <= tt <= end]
            if not win:
                continue
            n += 1
            his.append((max(p for _, p in win) / px - 1) * 100)
            los.append((min(p for _, p in win) / px - 1) * 100)
            th = next((tt for tt, p in win if p >= px * (1 + a.target / 100)), None)
            tl = next((tt for tt, p in win if p <= px * (1 - a.stop / 100)), None)
            if th and (not tl or th < tl):
                hit_t += 1
            if tl and (not th or tl < th):
                hit_s += 1
            all_rows.append({"day": day, "t": t, "code": c, "name": e.get("name"), "px": px,
                             "hi": max(p for _, p in win), "lo": min(p for _, p in win),
                             "hit_target_first": bool(th and (not tl or th < tl)),
                             "hit_stop_first": bool(tl and (not th or tl < th))})
        L.append(f"| {day} | {len(ev)} | {n} | {hit_t} ({hit_t/n:.0%}) | {hit_s} ({hit_s/n:.0%}) | "
                 f"{st.median(his):+.2f}% | {st.median(los):+.2f}% |" if n else
                 f"| {day} | {len(ev)} | 0 | - | - | - | - |")
    L += ["", "## 样本事件（前 20 条）", "", "| 日期 | 时间 | 代码 | 名称 | 价 | 窗口高 | 窗口低 | +2%先到 | -1%先到 |", "|---|---|---|---|---:|---:|---:|---|---|"]
    for r in all_rows[:20]:
        L.append(f"| {r['day']} | {r['t']} | {r['code']} | {r['name'] or ''} | {r['px']:g} | {r['hi']:g} | {r['lo']:g} | "
                 f"{'✓' if r['hit_target_first'] else ''} | {'✓' if r['hit_stop_first'] else ''} |")
    out = ROOT / "docs" / "review" / "s11_forward_20261107.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
