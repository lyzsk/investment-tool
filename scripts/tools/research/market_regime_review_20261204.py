# -*- coding: utf-8 -*-
"""market_regime_review_20261204.py — 10/26–12/03 市场情境分段（零 token，数据驱动）。

用每日指数 kline_day + theme_board.mood + global_kline（NDX）：
  指数趋势、市场广度、涨停/炸板/封板率/最高板、外围纳指涨跌；
按规则自动分情境，输出逐日表 + 每段汇总。
"""
import json
import statistics as ST
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MKT = ROOT / "downloads" / "market"
DAYS = sorted(p.name for p in MKT.glob("20??-??-??") if "2026-10-26" <= p.name <= "2026-12-03"
              and (p / "kline_day.jsonl").exists())
IDX = {"sh000001": "上证", "sz399006": "创业板", "sz399303": "国证2000"}


def load(day, fn):
    p = MKT / day / fn
    if not p.exists():
        return []
    out = []
    for l in p.open(encoding="utf-8", errors="replace"):
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def main():
    rows = []
    for d in DAYS:
        idx = {}
        for r in load(d, "kline_day.jsonl"):
            s = str(r.get("symbol") or "")
            if s in IDX:
                idx[s] = r
        mood = {}
        p = ROOT / "results/_live" / d / "theme_board.json"
        if p.exists():
            mood = json.loads(p.read_text(encoding="utf-8")).get("mood") or {}
        us = {}
        for r in load(d, "global_kline.jsonl"):
            if r.get("symbol") == "us.NDX":
                us = r
        row = {"D": d, "mood": mood}
        for s, nm in IDX.items():
            r = idx.get(s) or {}
            try:
                row[nm] = (float(r["close"]) / float(r["preClose"]) - 1) * 100
                row[nm + "_close"] = float(r["close"])
            except (KeyError, TypeError, ValueError):
                row[nm] = None
        try:
            row["NDX"] = (float(us["close"]) / float(us["preClose"]) - 1) * 100
            row["NDX_close"] = float(us["close"])
        except (KeyError, TypeError, ValueError):
            row["NDX"] = None
        rows.append(row)
    # 情境规则（同时考虑指数、广度、情绪）
    for i, r in enumerate(rows):
        m = r["mood"]
        zt, zb, dt_, seal = m.get("zt"), m.get("zb"), m.get("dt"), m.get("seal")
        rise, fall = m.get("rise"), m.get("fall")
        br = rise / max(1, rise + fall) if rise is not None and fall is not None else None
        sh, gz = r["上证"], r["国证2000"]
        top = ",".join(m.get("top") or [])
        prev = rows[i - 1] if i else None
        # 先极端情绪，再指数趋势
        if zt is not None and zb is not None and seal is not None and (seal <= 60 or (dt_ or 0) >= 10):
            stage = "退潮/风险释放"
        elif zt is not None and zt >= 60 and seal is not None and seal >= 70 and (m.get("ladder") or {}).get("4板+"):
            stage = "高潮/高标抱团"
        elif br is not None and br < 0.3:
            stage = "普跌/冰点"
        elif sh is not None and gz is not None and sh > gz + 0.5:
            stage = "权重护盘/个股弱"
        else:
            stage = "震荡/结构行情"
        r["br"] = br
        r["stage"] = stage
        r["top"] = top
    out = ROOT / "results/live/market_regime_review_20261204"
    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        m = r["mood"]
        print(f"{r['D']} {r['stage']} 上证{r['上证']:+.2f}% 创业板{r['创业板']:+.2f}% 国证2000{r['国证2000']:+.2f}% "
              f"涨{m.get('rise')}/跌{m.get('fall')} 涨停{m.get('zt')} 炸板{m.get('zb')} 封板{m.get('seal')} "
              f"最高{','.join(m.get('top') or [])} NDX{r['NDX'] if r['NDX'] is not None else '-'}", flush=True)
    groups = defaultdict(list)
    for r in rows:
        groups[r["stage"]].append(r)
    print("\n== 情境汇总")
    for k, v in groups.items():
        def ch(key):
            vals = [x[key] for x in v if x.get(key) is not None]
            return (v[0].get(key + "_close"), v[-1].get(key + "_close"), len(vals))
        print(f"{k}: {v[0]['D']}~{v[-1]['D']} n={len(v)} 日; "
              f"上证日均{ST.fmean([x['上证'] for x in v if x['上证'] is not None]):+.2f}% "
              f"国证日均{ST.fmean([x['国证2000'] for x in v if x['国证2000'] is not None]):+.2f}%")
    print("WROTE", out.with_suffix(".json"))


if __name__ == "__main__":
    main()
