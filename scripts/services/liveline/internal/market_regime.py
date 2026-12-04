# -*- coding: utf-8 -*-
"""market_regime.py — 实时市况标签（零 token，供 signals/补位共用）。

as-of：只用 <=upto 的 index_snap、分钟线和 theme_board/mood。
输出：权重护盘/个股弱、退潮/风险释放、高潮/高标抱团、震荡/结构行情。
不直接推导买卖；signals.py 只对"权重护盘/个股弱"的主链买入卡降级观察（样本内仅2笔均-1.66%，低置信）。
"""
import json
import statistics as ST
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"
LIVE = ROOT / "results" / "_live"
IDX = ("sh000001", "sz399006", "sz399303")


def _read_jsonl(p):
    if not p.exists():
        return []
    out = []
    for l in p.open(encoding="utf-8", errors="replace"):
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def asof(day, upto="09:41:59"):
    """返回市况及证据；缺数据标 missing，不猜。"""
    last = {}
    for r in _read_jsonl(MKT / day / "index_snap.jsonl"):
        s, t = str(r.get("s") or ""), str(r.get("t") or "")
        if s in IDX and t[:5] <= upto[:5]:
            last[s] = r
    changes = {}
    for s in IDX:
        r = last.get(s) or {}
        try:
            changes[s] = (float(r["p"]) / float(r["pc"]) - 1) * 100
        except (KeyError, TypeError, ValueError):
            pass
    # 广度：当日分钟（extra→minute→live 合并），upto 前最新一根 close vs preClose
    kd = {str(r.get("symbol") or "")[2:]: r for r in _read_jsonl(MKT / day / "kline_day.jsonl")}
    mn = {}
    for fn in ("kline_minute_extra.jsonl", "kline_minute.jsonl", "kline_minute_live.jsonl"):
        for r in _read_jsonl(MKT / day / fn):
            s, hm = str(r.get("symbol") or "")[2:], str(r.get("barTime") or "")[11:16]
            if len(s) == 6 and len(hm) == 5 and hm <= upto[:5]:
                mn[s] = r
    rise = fall = 0
    for c, b in mn.items():
        pc = float((kd.get(c) or {}).get("preClose") or 0)
        if pc <= 0:
            continue
        try:
            px = float(b["close"])
        except (KeyError, TypeError, ValueError):
            continue
        rise += px > pc
        fall += px < pc
    br = rise / max(1, rise + fall) if rise + fall else None
    mood = {}
    p = LIVE / day / "theme_board.json"
    if p.exists():
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            # 防未来函数：theme_board 的 mood 只能在自身生成时刻 <= as-of 时使用；
            # 盘后文件（如 15:02）不得参与 09:41 回放。
            if str(doc.get("at") or "") <= upto:
                mood = doc.get("mood") or {}
        except (OSError, ValueError):
            pass
    zt, seal, dt_ = mood.get("zt"), mood.get("seal"), mood.get("dt")
    sh, gz = changes.get("sh000001"), changes.get("sz399303")
    if sh is not None and gz is not None and br is not None and sh > gz + 0.5 and br < 0.45:
        stage = "权重护盘/个股弱"
    elif (seal is not None and seal <= 60) or (dt_ is not None and dt_ >= 10) or (br is not None and br < 0.30):
        stage = "退潮/风险释放"
    elif zt is not None and zt >= 60 and seal is not None and seal >= 70 and br is not None and br >= 0.55:
        stage = "高潮/高标抱团"
    else:
        stage = "震荡/结构行情"
    return {"D": day, "upto": upto, "stage": stage, "idx": {k: round(v, 2) for k, v in changes.items()},
            "rise": rise, "fall": fall, "br": round(br, 3) if br is not None else None,
            "zt": zt, "seal": seal, "dt": dt_,
            "quality": "partial" if not changes or br is None else "ok"}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--upto", default="09:41:59")
    a = ap.parse_args()
    print(json.dumps(asof(a.date, a.upto), ensure_ascii=False, indent=1))
