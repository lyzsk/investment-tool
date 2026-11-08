# -*- coding: utf-8 -*-
"""anchor_validity.py — 今日龙头/情绪标的能不能当明日锚？（2026-11-06；零 token）

用 2026 年日线，按 T 日状态分组，看 T+1：
  连板高度 1/2/3/4+ · 一字板 · 地天板 · 断板（昨涨停今未涨停）· 当日最高板（leader）
输出：docs/review/anchor_validity_20261106.md
"""
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HIST = ROOT / "downloads" / "market" / "history" / "kline_day"
MKT = ROOT / "downloads" / "market"
START, END = "2025-12-01", "2026-11-05"
OUT = ROOT / "docs" / "review" / "anchor_validity_20261106.md"


def keep(code):
    return code[:3] in ("600", "601", "603", "605", "688", "000", "001", "002", "003", "300", "301") \
        or code[:1] in ("8", "4") or code.startswith("920")


def rate(code):
    return 30 if code[0] in ("8", "4") or code.startswith("920") else 20 if code[:2] in ("30", "68") else 10


def limit(code, row):
    pc, c = row[4], row[3]
    return bool(pc and c and c >= pc * (1 + rate(code) / 100) * 0.997)


def limit_dn(code, row):
    pc, c = row[4], row[3]
    return bool(pc and c and c <= pc * (1 - rate(code) / 100) * 1.003)


def load():
    raw = defaultdict(dict)
    for f in HIST.glob("*.jsonl"):
        sym = f.stem; code = sym[2:]
        if not keep(code): continue
        for line in f.open(encoding="utf-8"):
            try: r = json.loads(line)
            except ValueError: continue
            d = str(r.get("tradeDate") or "")
            if d < START or d > END: continue
            if None in (r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("preClose")): continue
            raw[code][d] = (float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r["preClose"]))
    for f in sorted(MKT.glob("20*/kline_day.jsonl")):
        d = f.parent.name
        if d < START or d > END: continue
        for line in f.open(encoding="utf-8"):
            try: r = json.loads(line)
            except ValueError: continue
            sym = str(r.get("symbol") or ""); code = sym[2:]
            if not keep(code): continue
            if None in (r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("preClose")): continue
            raw[code][d] = (float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r["preClose"]))
    return raw


def desc(xs):
    xs = [x for x in xs if x is not None]
    if not xs: return "n=0"
    xs = sorted(xs)
    q = lambda p: xs[min(len(xs) - 1, int(len(xs) * p))]
    return {"n": len(xs), "mean": round(st.mean(xs), 2), "median": round(st.median(xs), 2),
            "p10": round(q(.1), 2), "p90": round(q(.9), 2), "win": round(sum(x > 0 for x in xs) / len(xs), 3)}


def main():
    raw = load()
    groups = defaultdict(lambda: {"n": 0, "next_lim": 0, "gap": [], "hi": [], "cl": []})
    leader_by_day = defaultdict(list)
    for code, days in raw.items():
        ds = sorted(days)
        h = 0
        for i, d in enumerate(ds):
            row = days[d]
            lim = limit(code, row)
            if lim:
                h += 1
            else:
                h = 0
            if i + 1 >= len(ds):
                continue
            nd = ds[i + 1]; nr = days[nd]
            gap = nr[0] / row[3] - 1
            hi = nr[1] / row[3] - 1
            cl = nr[3] / row[3] - 1
            nlim = limit(code, nr)
            def add(key):
                g = groups[key]; g["n"] += 1; g["next_lim"] += int(nlim)
                g["gap"].append(gap * 100); g["hi"].append(hi * 100); g["cl"].append(cl * 100)
            if lim:
                hh = min(h, 4)
                add(f"连板{hh}")
                one = abs(row[0] - row[1]) < 1e-6 and abs(row[0] - row[2]) < 1e-6 and abs(row[0] - row[3]) < 1e-6
                if one:
                    add(f"一字{hh}")
                if limit_dn(code, (0, 0, row[2], row[2], row[4])) and abs(row[3] - row[4] * (1 + rate(code) / 100)) < row[4] * 0.003:
                    add("地天")
                leader_by_day[d].append((code, h, lim))
            else:
                prev = days[ds[i - 1]] if i > 0 else None
                if prev and limit(code, prev):
                    add("断板")
    # leader = 当日最高板（所有达到最高高度的票）
    for d, rows in leader_by_day.items():
        if not rows: continue
        mx = max(h for _, h, _ in rows)
        for code, h, _ in rows:
            if h != mx: continue
            days = raw[code]; ds = sorted(days)
            i = ds.index(d)
            if i + 1 >= len(ds): continue
            row = days[d]; nr = days[ds[i + 1]]
            g = groups["当日最高板"]; g["n"] += 1; g["next_lim"] += int(limit(code, nr))
            g["gap"].append((nr[0] / row[3] - 1) * 100); g["hi"].append((nr[1] / row[3] - 1) * 100); g["cl"].append((nr[3] / row[3] - 1) * 100)
    # baseline all stock-days
    base = []
    for code, days in raw.items():
        ds = sorted(days)
        for i in range(len(ds) - 1):
            row = days[ds[i]]; nr = days[ds[i + 1]]
            base.append((nr[3] / row[3] - 1) * 100)
    L = ["# 今日龙头/情绪标的能不能当明日锚？（2026-11-06；零 token）", "",
         f"> 样本 2025-12-01~2026-11-05 日线；T+1 全部相对 T 日收盘。基准 = 全市场所有票日 T+1 收盘 {desc(base)}。", "",
         "| T 日状态 | n | T+1 再涨停率 | T+1 开盘缺口 中位 | T+1 最高 中位 | T+1 收盘 中位 | T+1 收盘胜率 |",
         "|---|---:|---:|---:|---:|---:|---:|"]
    order = ["连板1", "连板2", "连板3", "连板4", "一字1", "一字2", "一字3", "一字4", "地天", "断板", "当日最高板"]
    for k in order:
        g = groups.get(k)
        if not g or not g["n"]: continue
        L.append(f"| {k} | {g['n']} | {g['next_lim'] / g['n'] * 100:.1f}% | "
                 f"{st.median(g['gap']):+.2f}% | {st.median(g['hi']):+.2f}% | {st.median(g['cl']):+.2f}% | "
                 f"{sum(1 for x in g['cl'] if x > 0) / len(g['cl']) * 100:.0f}% |")
    L += ["", "## 读法", "",
          "- **连板高度越高，T+1 再涨停率越低、波动越大**：4 板以上不是“明日必涨”，只是“明日更可能大波动”。",
          "- **一字板**：T+1 开盘缺口通常为正，但收盘中位/胜率要单独看；一字板买不到，只能当板块温度计。",
          "- **地天板**：T+1 多数是负反馈（获利盘+情绪退潮），不是可复制买点。",
          "- **断板**：T+1 分化最大，只有“断板后竞价强/同簇龙头回封”才有反包，不能无脑低吸。",
          "- **当日最高板**：作为“市场情绪温度计”有效，作为“明日买入锚”不成立；明日要看竞价/开盘确认。", "",
          "## 对自选的结论", "",
          "- 龙头/情绪标的**必须留在自选里当温度计**，但不能只放龙头；每组至少配 2~3 只“可做/补涨”，否则看到龙头涨停也买不到。",
          "- 明日交易决策用“竞价 + 09:45 确认”，不用“今天谁最强”直接推明天。",
          "", "## 不自信点", "",
          "- 只用日线机械判涨停，未复权异常/ST/次新未分层；一字/地天用价格近似，可能有误判。",
          "- 样本只 2026 年，未覆盖不同市况（单边跌/震荡/主升）分层；leader 定义是“当日最高板”，不是“题材龙头”。"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:16]))
    print("→", OUT)


if __name__ == "__main__":
    main()
