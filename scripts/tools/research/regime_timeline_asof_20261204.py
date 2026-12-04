# -*- coding: utf-8 -*-
"""regime_timeline_asof_20261204.py — 从原始时间戳重建统一市况（零 token）。

阶段阈值先完全沿用 market_regime.py，避免“补字段”与“改分类”同时发生：
  权重护盘/个股弱 > 退潮/风险释放 > 高潮/高标抱团 > 震荡/结构行情。
新增证据：最高板、题材强度、外围；外围只作风险标签，不独立改阶段。
"""
import bisect
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MKT = ROOT / "downloads/market"
IDX = ("sh000001", "sz399006", "sz399303")


def read_jsonl(p):
    if not p.exists():
        return []
    out = []
    for line in p.open(encoding="utf-8", errors="replace"):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


class RegimeTimeline:
    def __init__(self):
        self.days = {}

    def _load(self, d):
        if d in self.days:
            return self.days[d]
        idx = {}
        for r in read_jsonl(MKT / d / "index_snap.jsonl"):
            s, t = str(r.get("s") or ""), str(r.get("t") or "")
            if s in IDX and t:
                idx.setdefault(s, []).append((t, r))
        for s in idx:
            idx[s].sort(key=lambda x: x[0])
        mood = sorted((x for x in read_jsonl(MKT / d / "mood.jsonl") if x.get("t")),
                      key=lambda x: x["t"])
        glob = {}
        for r in read_jsonl(MKT / d / "global_kline.jsonl"):
            if str(r.get("tradeDate") or "") >= d:
                continue
            try:
                pct = (float(r["close"]) / float(r["preClose"]) - 1) * 100
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
            glob[str(r.get("symbol") or "")] = {"date": r.get("tradeDate"), "pct": pct}
        self.days[d] = {"idx": idx, "mood": mood, "global": glob}
        return self.days[d]

    @staticmethod
    def _latest(rows, t):
        if not rows:
            return None
        times = [x[0] for x in rows]
        i = bisect.bisect_right(times, t) - 1
        return rows[i][1] if i >= 0 else None

    @staticmethod
    def _theme(mood):
        cnt = Counter()
        for row in mood.get("up") or []:
            if len(row) < 4:
                continue
            text = str(row[3] or "")
            for token in {x for x in re.split(r"[+/、，,\s]+", text) if x and x != "ST股"}:
                cnt[token] += 1
        if not cnt:
            return {"theme_n": 0, "top_theme": None, "top_theme_n": 0, "top_theme_share": None}
        top, n = cnt.most_common(1)[0]
        return {"theme_n": len(cnt), "top_theme": top, "top_theme_n": n,
                "top_theme_share": round(n / max(1, len(mood.get("up") or [])), 3)}

    @staticmethod
    def _max_board(mood):
        out = 0
        for s in mood.get("top") or []:
            m = re.search(r"(\d+)板", str(s))
            if m:
                out = max(out, int(m.group(1)))
        ladder = mood.get("ladder") or {}
        if not out:
            out = 4 if ladder.get("4板+") else 3 if ladder.get("3板") else 2 if ladder.get("2板") else 1 if ladder.get("首板") else 0
        return out

    def asof(self, d, t):
        z = self._load(d)
        changes = {}
        for s in IDX:
            r = self._latest(z["idx"].get(s) or [], t) or {}
            try:
                changes[s] = (float(r["p"]) / float(r["pc"]) - 1) * 100
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                pass
        mt = [x["t"] for x in z["mood"]]
        i = bisect.bisect_right(mt, t) - 1
        mood = z["mood"][i] if i >= 0 else {}
        try:
            rise, fall = int(mood.get("rise") or 0), int(mood.get("fall") or 0)
            br = rise / (rise + fall) if rise + fall else None
        except (TypeError, ValueError):
            rise = fall = 0
            br = None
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
        glob = z["global"]
        ndx = (glob.get("us.NDX") or {}).get("pct")
        spx = (glob.get("us.SPX") or {}).get("pct")
        risk = "暴跌" if min([x for x in (ndx, spx) if x is not None] or [0]) <= -2 else "偏弱" if min([x for x in (ndx, spx) if x is not None] or [0]) <= -1 else "中性"
        # 外围修复仅为证据字段，不独立改变stage或买卖。
        def open_change(symbol):
            rows = [x for x in z["idx"].get(symbol) or [] if "09:25:00" <= x[0] <= "09:30:59"]
            if not rows:
                return None
            r = rows[0][1]
            try:
                return (float(r["p"]) / float(r["pc"]) - 1) * 100
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                return None
        sh0, gz0 = open_change("sh000001"), open_change("sz399303")
        first_mood = z["mood"][0] if z["mood"] else {}
        try:
            br0 = first_mood["rise"] / (first_mood["rise"] + first_mood["fall"])
        except (KeyError, TypeError, ZeroDivisionError):
            br0 = None
        low_open = sh0 is not None and sh0 < 0
        index_repair = sh is not None and gz is not None and sh0 is not None and gz0 is not None and sh >= sh0 + 0.3 and gz >= gz0 + 0.2
        breadth_repair = br is not None and br0 is not None and br >= br0 + 0.10 and (mood.get("avg") or 0) > 0
        repair = bool(risk == "暴跌" and mood and low_open and index_repair and breadth_repair)
        return {"D": d, "upto": t, "stage": stage,
                "idx": {k: round(v, 3) for k, v in changes.items()},
                "mood_t": mood.get("t"), "rise": rise, "fall": fall,
                "br": round(br, 3) if br is not None else None, "avg": mood.get("avg"),
                "zt": zt, "zb": mood.get("zb"), "seal": seal, "dt": dt_,
                "max_board": self._max_board(mood), **self._theme(mood),
                "global": {k: round(v["pct"], 3) for k, v in glob.items()},
                "global_risk": risk, "low_open": low_open, "index_repair": index_repair,
                "breadth_repair": breadth_repair, "repair_confirmed": repair,
                "quality": "ok" if mood and len(changes) >= 2 else "partial"}
