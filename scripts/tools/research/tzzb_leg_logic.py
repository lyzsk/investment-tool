# -*- coding: utf-8 -*-
"""tzzb_leg_logic.py — 从导师真实买卖腿推导可进 signal 的行为先验(11/7 建, 零 token)

为什么: skill 的 rules_index 是"话术/规则", samples.jsonl 是"真金白银的腿"。
本脚本不读自然语言, 只用腿的 time/price/qty + 日线, 统计:
  买入: 时段 / 价格在当日振幅的位置(低吸/半路/追高/打板) / 当天浮盈 / T+1 最高和收盘
  卖出: 时段 / 价格位置 / 卖后到收盘 / 卖后次日
  配对: 同一 ledger+code 的 BUY→SELL FIFO, 持有交易日数 + 收益
按 pattern 分组; 输出 results/_live/tzzb_leg_logic.json + docs/review/tzzb_leg_logic_<date>.md

注意: samples 自带的 next 字段很多是"最近可用日"不是真次日(日期差几十~几百天), 本脚本不用它,
      一律用 downloads/quotes/daily/<code>.json 重新对齐日期。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/tools/research/tzzb_leg_logic.py
"""
import collections
import glob
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILLS = ROOT / "skills"
DAILY = ROOT / "downloads" / "quotes" / "daily"
OUT = ROOT / "results" / "_live" / "tzzb_leg_logic.json"
MD = ROOT / "docs" / "review" / "tzzb_leg_logic_20261107.md"
SKIP = {"lianghuaxiaohaoshiyan-skill"}   # 与 lianghuaxiaohao 同一份样本, 去重


def time_bucket(t):
    t = str(t)[:5]
    if t < "09:30":
        return "竞价"
    if t < "10:00":
        return "早盘"
    if t < "11:30":
        return "上午"
    if t < "14:00":
        return "午后"
    if t < "14:57":
        return "尾盘"
    return "尾盘竞价"


def pos_bucket(p):
    if p is None:
        return "未知"
    if p <= 0.3:
        return "低吸"
    if p <= 0.7:
        return "半路"
    if p <= 0.9:
        return "追高"
    return "打板"


def dist(vals):
    v = [x for x in vals if x is not None]
    if not v:
        return None
    v = sorted(v)
    n = len(v)
    return {"n": n, "中位": round(st.median(v), 2), "均值": round(st.fmean(v), 2),
            "P25": round(v[max(0, n // 4)], 2), "P75": round(v[min(n - 1, n * 3 // 4)], 2),
            "最好": round(v[-1], 2), "最差": round(v[0], 2),
            ">0比例": round(sum(1 for x in v if x > 0) / n, 3)}


def load_daily(code):
    p = DAILY / f"{code}.json"
    if not p.exists():
        return None
    try:
        j = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ks = [x for x in (j.get("klines") or []) if x.get("d") and x.get("c")]
    ks.sort(key=lambda x: x["d"])
    return {x["d"]: x for x in ks}, [x["d"] for x in ks]


def bar_of(day, code, cache):
    if code not in cache:
        cache[code] = load_daily(code)
    d = cache[code]
    if not d:
        return None, None
    bars, days = d
    b = bars.get(day)
    if not b:
        return None, None
    i = days.index(day)
    nxt = bars.get(days[i + 1]) if i + 1 < len(days) else None
    return b, nxt


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rows = []
    for f in sorted(glob.glob(str(SKILLS / "*-skill" / "persona" / "samples.jsonl"))):
        skill = Path(f).parts[-3]
        if skill in SKIP:
            continue
        for line in open(f, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("side") not in ("BUY", "SELL"):
                continue
            if not (r.get("date") and r.get("first_t") and r.get("avg_px")):
                continue
            r["_skill"] = skill
            rows.append(r)

    cache = {}
    buy_time, sell_time = collections.Counter(), collections.Counter()
    buy_pos, sell_pos = collections.Counter(), collections.Counter()
    buy_day_ret, buy_next_high, buy_next_close = [], [], []
    sell_after_close, sell_next_close = [], []
    by_skill = collections.defaultdict(lambda: {"buy": 0, "sell": 0, "buy_time": collections.Counter(),
                                                "buy_pos": collections.Counter(), "sell_time": collections.Counter(),
                                                "sell_pos": collections.Counter()})
    by_pattern = collections.defaultdict(lambda: {"buy": 0, "pos": collections.Counter(),
                                                  "t1_high": [], "t1_close": [], "hold": []})
    pairs = collections.defaultdict(list)
    queues = collections.defaultdict(collections.deque)
    no_daily = 0

    for r in sorted(rows, key=lambda x: (x["_skill"], str(x.get("code")), x["date"], x["first_t"])):
        code, day, px = str(r.get("code")), r["date"], float(r["avg_px"])
        b, nxt = bar_of(day, code, cache)
        if not b:
            no_daily += 1
            continue
        o, h, l, c = (float(b["o"]), float(b["h"]), float(b["l"]), float(b["c"]))
        pos = (px - l) / (h - l) if h > l else None
        tb = time_bucket(r["first_t"])
        z = by_skill[r["_skill"]]
        if r["side"] == "BUY":
            buy_time[tb] += 1
            buy_pos[pos_bucket(pos)] += 1
            z["buy"] += 1
            z["buy_time"][tb] += 1
            z["buy_pos"][pos_bucket(pos)] += 1
            buy_day_ret.append((c / px - 1) * 100)
            if nxt:
                buy_next_high.append((float(nxt["h"]) / px - 1) * 100)
                buy_next_close.append((float(nxt["c"]) / px - 1) * 100)
            pat = (r.get("dimensions") or {}).get("pattern") or "未知"
            bp = by_pattern[pat]
            bp["buy"] += 1
            bp["pos"][pos_bucket(pos)] += 1
            if nxt:
                bp["t1_high"].append((float(nxt["h"]) / px - 1) * 100)
                bp["t1_close"].append((float(nxt["c"]) / px - 1) * 100)
            queues[(r["_skill"], code)].append((day, px, r["first_t"]))
        else:
            sell_time[tb] += 1
            sell_pos[pos_bucket(pos)] += 1
            z["sell"] += 1
            z["sell_time"][tb] += 1
            z["sell_pos"][pos_bucket(pos)] += 1
            sell_after_close.append((c / px - 1) * 100)
            if nxt:
                sell_next_close.append((float(nxt["c"]) / px - 1) * 100)
            q = queues.get((r["_skill"], code))
            if q:
                bd, bp, bt = q.popleft()
                d0 = cache[code][1]
                try:
                    hold = d0.index(day) - d0.index(bd)
                except ValueError:
                    hold = None
                ret = (px / bp - 1) * 100
                pairs[r["_skill"]].append({"hold": hold, "ret": ret, "same_day": hold == 0})
                pat = (r.get("dimensions") or {}).get("pattern") or "未知"
                if hold is not None:
                    by_pattern[pat]["hold"].append(hold)

    out = {
        "n_legs": len(rows), "no_daily": no_daily,
        "buy_time": dict(buy_time), "sell_time": dict(sell_time),
        "buy_pos": dict(buy_pos), "sell_pos": dict(sell_pos),
        "buy_day_ret": dist(buy_day_ret),
        "buy_t1_high": dist(buy_next_high), "buy_t1_close": dist(buy_next_close),
        "sell_after_close": dist(sell_after_close), "sell_next_close": dist(sell_next_close),
        "by_skill": {k: {"buy": v["buy"], "sell": v["sell"], "buy_time": dict(v["buy_time"]),
                         "buy_pos": dict(v["buy_pos"]), "sell_time": dict(v["sell_time"]),
                         "sell_pos": dict(v["sell_pos"])} for k, v in by_skill.items()},
        "by_pattern": {k: {"buy": v["buy"], "pos": dict(v["pos"]), "t1_high": dist(v["t1_high"]),
                           "t1_close": dist(v["t1_close"]), "hold": dist(v["hold"])}
                       for k, v in by_pattern.items()},
        "pairs": {k: {"n": len(v), "hold": dist([x["hold"] for x in v]),
                      "ret": dist([x["ret"] for x in v]),
                      "same_day_ratio": round(sum(1 for x in v if x["same_day"]) / len(v), 3) if v else None}
                  for k, v in pairs.items()},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1)[:4000])
    print(f"\n[written] {OUT}")


if __name__ == "__main__":
    main()
