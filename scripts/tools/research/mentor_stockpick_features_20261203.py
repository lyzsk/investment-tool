# -*- coding: utf-8 -*-
"""mentor_stockpick_features_20261203.py — 导师首板选股特征拆解（零 token）。

问题：首板形态本身无效（全市场 50% 胜率），导师选的首板去重后 7/10 胜——差异在选股。
对 5 位导师全部 prev_board=1 的腿（按日+票去重）计算可计算特征：
  price      买价（低价/高价）
  pos        首板日在前 20 日箱体的位置（低位启动 vs 高位加速）
  run20      首板前 20 日涨幅（是否已大涨）
  amt        首板日成交额（盘子/流动性）
  hot        是否昨日题材热（涨停≥3 家的题材成员）
  open       次日开盘涨幅
按特征分组看腿实际收益 ret，找 n≥10 且正期望的组合，供下一步回测。
"""
import csv
import json
import statistics as ST
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
import regime_fill_probe_20261203 as RP  # noqa: E402

FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def stat(vals):
    if not vals:
        return "n=0"
    return f"n={len(vals)} 胜{sum(v > 0 for v in vals) / len(vals) * 100:.0f}% 均{ST.fmean(vals):+.2f}% 中位{ST.median(vals):+.2f}%"


def main():
    legs = {}
    with (ROOT / "results/live/mentor_leg_full2_20261202.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["ledger"] in FIVE and r["is_cb"] == "False" and r["prev_board"] == "1":
                legs.setdefault((r["d"], r["code"]), r)
    print("首板去重腿 n=", len(legs), flush=True)
    hot_cache = {}

    def hot(d):
        if d not in hot_cache:
            hot_cache[d] = RP.hot_theme_codes(d)
        return hot_cache[d]

    # 全历史日线（downloads/quotes/daily，2024 起前复权），klines: d/o/c/h/l/v/a
    def series_of(c):
        p = ROOT / "downloads/quotes/daily" / f"{c}.json"
        if not p.exists():
            return []
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("klines") or []
        except (OSError, ValueError):
            return []

    feats = []
    for (d, c), r in legs.items():
        ks = series_of(c)
        idx = next((i for i, x in enumerate(ks) if x["d"] == d), None)
        if idx is None or idx < 22:
            continue
        today = ks[idx]
        prev20 = ks[idx - 21:idx - 1]
        try:
            hi = max(float(x["h"]) for x in prev20)
            lo = min(float(x["l"]) for x in prev20)
            cl = float(today["c"])
            bp = float(r["bp"])
            pos = (cl - lo) / (hi - lo) if hi > lo else 0.5
            run20 = (cl / float(ks[idx - 20]["c"]) - 1) * 100
            amt = float(today.get("a") or 0) or float(today["v"]) * 100 * cl
            po = float(r.get("pct_open") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        pd = ks[idx - 1]["d"]
        feats.append({"d": d, "code": c, "ledger": r["ledger"], "ret": float(r["ret"]),
                      "price": bp, "pos": pos, "run20": run20, "amt": amt,
                      "hot": c in hot(pd), "open": po})
    print("可计算特征样本 n=", len(feats), flush=True)

    groups = defaultdict(list)
    for f in feats:
        groups["全部"].append(f)
        groups[f"price<5" if f["price"] < 5 else ("price5-15" if f["price"] < 15 else ("price15-30" if f["price"] < 30 else "price>30"))].append(f)
        groups[f"pos<0.2" if f["pos"] < 0.2 else ("pos0.2-0.5" if f["pos"] < 0.5 else ("pos0.5-0.8" if f["pos"] < 0.8 else "pos>0.8"))].append(f)
        groups[f"run20<0" if f["run20"] < 0 else ("run20_0-20" if f["run20"] < 20 else ("run20_20-50" if f["run20"] < 50 else "run20>50"))].append(f)
        groups["hot" if f["hot"] else "not_hot"].append(f)
        groups[f"amt<3亿" if f["amt"] < 3e8 else ("amt3-10亿" if f["amt"] < 1e9 else "amt>10亿")].append(f)
        groups[f"open<0" if f["open"] < 0 else "open>=0"].append(f)
    for k in sorted(groups):
        print(f"  {k}: {stat([f['ret'] for f in groups[k]])}", flush=True)
    # 组合：低位+低价 / 低位+hot / 低位+未大涨
    combos = {
        "pos<0.3 & price<15": lambda f: f["pos"] < 0.3 and f["price"] < 15,
        "pos<0.3 & hot": lambda f: f["pos"] < 0.3 and f["hot"],
        "pos<0.3 & run20<20": lambda f: f["pos"] < 0.3 and f["run20"] < 20,
        "pos<0.3 & price<15 & hot": lambda f: f["pos"] < 0.3 and f["price"] < 15 and f["hot"],
        "pos<0.3 & price<15 & run20<20": lambda f: f["pos"] < 0.3 and f["price"] < 15 and f["run20"] < 20,
        "pos<0.5 & price<15 & hot": lambda f: f["pos"] < 0.5 and f["price"] < 15 and f["hot"],
        "pos<0.3 & price<15 & open<2": lambda f: f["pos"] < 0.3 and f["price"] < 15 and f["open"] < 2,
    }
    print("== 组合:", flush=True)
    for name, fn in combos.items():
        sub = [f for f in feats if fn(f)]
        print(f"  {name}: {stat([f['ret'] for f in sub])}", flush=True)
    # 导师成功/失败对照（最低价/高位示例）
    print("== 低价低位组合明细（前 20）:", flush=True)
    for f in sorted([f for f in feats if f["pos"] < 0.3 and f["price"] < 15], key=lambda x: -x["ret"])[:20]:
        print(f"  {f['d']} {f['code']} {f['ledger']} price{f['price']:.2f} pos{f['pos']:.2f} "
              f"run20{f['run20']:+.0f}% hot{f['hot']} ret{f['ret']:+.1f}%", flush=True)


if __name__ == "__main__":
    main()
