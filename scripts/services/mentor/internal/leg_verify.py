# -*- coding: utf-8 -*-
"""leg_verify.py — 买入腿 T+1 验证（2026-11-10 凌晨，用户令；零 token）

为什么：用户要的是"信号给出来的买，T+1 能不能卖获利"——不是收盘均值，是盘中可卖价。
做法：读全部选手买卖腿（tzzb change_bs）→ 匹配次日日线（feat.parquet）→ 统计次日最高/开盘/收盘/最低相对买入价。
口径：T 日买入腿价格 = 买入价；T+1 = 该票下一交易日；最高价 ≠ 可成交价（实盘要打折）。
用法：
  python leg_verify.py [--date 2026-11-09] [--ledger liuyiqing] [--since 2025-09-25] [--json]
"""
import argparse
import glob
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
FEAT = ROOT / "results" / "kline" / "_scen_v2" / "feat.parquet"
TYPES = ["连板中", "首板", "炸板", "断板", "跌停", "跌停失败", "大涨", "大跌", "箱体震荡", "趋势"]


def load_legs(since=None, ledger=None, date=None):
    out = []
    for f in glob.glob(str(ROOT / "downloads" / "tzzb" / "*" / "change_bs_*.json")):
        led = os.path.basename(os.path.dirname(f))
        if led.startswith("_") or (ledger and led != ledger):
            continue
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for r in (d.get("ex_data") or {}).get("change_list") or []:
            if str(r.get("op")) != "1":
                continue
            td = str(r.get("trans_date") or "")[:10]
            if not td or (since and td < since) or (date and td != date):
                continue
            code = r.get("stock_code")
            px = float(r.get("trans_price") or 0)
            if not code or px <= 0:
                continue
            out.append({"ledger": led, "d": td, "code": code, "name": r.get("stock_name"), "px": px})
    return out


def match(legs):
    """11/10: 用 feat.parquet（2024-01 起，数据完整）；jsonl 只有 2026 年，不能用。"""
    df = pd.read_parquet(FEAT, columns=["symbol", "trade_date", "open", "high", "low", "close", "typ", "boards"])
    df["code"] = df["symbol"].str[-6:]
    df = df.sort_values(["code", "trade_date"])
    for c in ("open", "high", "low", "close"):
        df["n_" + c] = df.groupby("code")[c].shift(-1)
    for k in (2, 3):   # 11/10：保留 T+2/T+3 观察点，未发生的结果不冒充已验证
        df[f"n{k}_high"] = df.groupby("code")["high"].shift(-k)
        df[f"n{k}_close"] = df.groupby("code")["close"].shift(-k)
    lk = df.set_index(["code", "trade_date"])[["n_open", "n_high", "n_low", "n_close", "n2_high", "n2_close", "n3_high", "n3_close", "typ", "boards"]]
    rows = []
    for l in legs:
        c, d = l["code"], l["d"]
        if c[:2] in ("11", "12"):
            continue
        try:
            r = lk.loc[(c, d)]
        except KeyError:
            continue
        if pd.isna(r["n_high"]) or l["px"] <= 0:
            continue
        p = l["px"]
        r_hi = float((r["n_high"] / p - 1) * 100)
        if r_hi < -50 or r_hi > 50:
            continue
        rows.append({
            "ledger": l["ledger"], "d": d, "code": c,
            "r_hi": r_hi, "r_open": float((r["n_open"] / p - 1) * 100),
            "r_cl": float((r["n_close"] / p - 1) * 100), "r_lo": float((r["n_low"] / p - 1) * 100),
            "r2_hi": float((r["n2_high"] / p - 1) * 100) if pd.notna(r["n2_high"]) else None,
            "r2_cl": float((r["n2_close"] / p - 1) * 100) if pd.notna(r["n2_close"]) else None,
            "r3_hi": float((r["n3_high"] / p - 1) * 100) if pd.notna(r["n3_high"]) else None,
            "r3_cl": float((r["n3_close"] / p - 1) * 100) if pd.notna(r["n3_close"]) else None,
            "typ": int(r["typ"]) if pd.notna(r["typ"]) else -1,
            "boards": int(r["boards"]) if pd.notna(r["boards"]) else 0,
        })
    return rows


def stats(rows):
    if not rows:
        return {}
    hi = [x["r_hi"] for x in rows]
    lo = [x["r_lo"] for x in rows]
    cl = [x["r_cl"] for x in rows]
    op = [x["r_open"] for x in rows]
    return {
        "n": len(rows),
        "次日最高": {"均值": round(float(np.mean(hi)), 2), "中位": round(float(np.median(hi)), 2), "胜率": round(float(np.mean([1 if x > 0 else 0 for x in hi])) * 100, 1)},
        "次日开盘": {"均值": round(float(np.mean(op)), 2), "中位": round(float(np.median(op)), 2), "胜率": round(float(np.mean([1 if x > 0 else 0 for x in op])) * 100, 1)},
        "次日收盘": {"均值": round(float(np.mean(cl)), 2), "中位": round(float(np.median(cl)), 2), "胜率": round(float(np.mean([1 if x > 0 else 0 for x in cl])) * 100, 1)},
        "次日最低": {"均值": round(float(np.mean(lo)), 2), "中位": round(float(np.median(lo)), 2)},
        "冲高概率": {f"≥+{t}%": round(float(np.mean([1 if x >= t else 0 for x in hi])) * 100, 1) for t in (0, 1, 2, 3, 5)},
        "T+N观察": {
            key: {"n": len(v), "中位": round(float(np.median(v)), 2)} if v else None
            for key, v in [("T+2最高", [x["r2_hi"] for x in rows if x.get("r2_hi") is not None]),
                            ("T+2收盘", [x["r2_cl"] for x in rows if x.get("r2_cl") is not None]),
                            ("T+3最高", [x["r3_hi"] for x in rows if x.get("r3_hi") is not None]),
                            ("T+3收盘", [x["r3_cl"] for x in rows if x.get("r3_cl") is not None])]
        },
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--ledger")
    ap.add_argument("--since", default="2025-09-25")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    legs = load_legs(a.since, a.ledger, a.date)
    rows = match(legs)
    out = {"legs": len(legs), "matched": len(rows), "全部": stats(rows)}
    by_l = defaultdict(list)
    for r in rows:
        by_l[r["ledger"]].append(r)
    out["按选手"] = {k: stats(v) for k, v in sorted(by_l.items(), key=lambda kv: -len(kv[1])) if len(v) >= 100}
    by_t = defaultdict(list)
    for r in rows:
        by_t[r["typ"]].append(r)
    out["按票型"] = {(TYPES[k] if 0 <= k < len(TYPES) else str(k)): stats(v) for k, v in sorted(by_t.items(), key=lambda kv: -len(kv[1])) if len(v) >= 50}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        if not rows:
            print(f"买入腿 {len(legs)}，暂无可验证的次日行情；等待 T+1 数据")
            return 0
        s = out["全部"]
        print(f"买入腿 {len(legs)}，匹配 {len(rows)}")
        print(f"次日最高：均值 {s['次日最高']['均值']:+.2f}% 中位 {s['次日最高']['中位']:+.2f}% 胜率 {s['次日最高']['胜率']}%")
        print(f"次日收盘：均值 {s['次日收盘']['均值']:+.2f}% 中位 {s['次日收盘']['中位']:+.2f}%")
        print(f"次日最低：均值 {s['次日最低']['均值']:+.2f}% 中位 {s['次日最低']['中位']:+.2f}%")
        print(f"冲高概率：{s['冲高概率']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
