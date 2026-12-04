# -*- coding: utf-8 -*-
"""oversold_continuous_asof_20261204.py — 超跌D连续状态机的纯3秒 as-of 检测器。

只改触发过程，不改静态候选定义：
  60日跌幅>=30% + 昨日|涨跌|<4% + 缩量 + 非跌停。
09:15起用竞价虚拟撮合价更新价格；09:25起成交额增量按3秒价格方向累计阴/阳额。
首次“价格方向成交额差代理”>0（不是主动买额-主动卖额）且 当前价/昨收-1∈[-2%,+3%] 即触发；无10:00截止。
同一时刻多票触发，按该3秒成交额、累计成交额、代码排序选一只。
"""
import gzip
import json
import statistics as ST
from pathlib import Path

import oversold_fill as O
import signal_granularity_replay as R


class ContinuousOversold:
    def __init__(self, end):
        self.end = end
        self.hist = {}
        days = sorted(p.name for p in O.MKT.glob("20??-??-??")
                      if p.name <= end and (p / "kline_day.jsonl").exists())
        for d in days:
            for c, r in O.load_day(d).items():
                self.hist.setdefault(c, []).append((d, r))
        self.cache = {}

    def static_pool(self, d):
        out = {}
        for c, rows in self.hist.items():
            if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
                continue
            series = [(d0, r) for d0, r in rows if d0 < d]
            if len(series) < 25:
                continue
            last = series[-1][1]
            try:
                pc = float((R.dr(d).get(R.sym(c)) or {}).get("preClose") or 0)
                if pc <= 0:
                    continue
                base = series[-60][1] if len(series) >= 60 else series[0][1]
                drop = (float(last["close"]) / float(base["close"]) - 1) * 100
                if drop > -30:
                    continue
                chg = (float(last["close"]) / float(last["preClose"]) - 1) * 100
                if abs(chg) >= 4:
                    continue
                ld = float(last.get("limitDown") or 0)
                if ld > 0 and float(last["close"]) <= ld + 0.005:
                    continue
                vols = [float(r.get("volume") or 0) for _, r in series[-21:-1]
                        if float(r.get("volume") or 0) > 0]
                if vols and float(last.get("volume") or 0) > ST.fmean(vols):
                    continue
            except (TypeError, ValueError, KeyError):
                continue
            out[c] = {"pc": pc, "drop": drop}
        return out

    @staticmethod
    def _price(r):
        try:
            p = float(r.get("p") or 0)
            if p > 0:
                return p
            b, k = r.get("b") or [], r.get("k") or []
            bp = float(b[0][0]) if b and b[0] else 0
            kp = float(k[0][0]) if k and k[0] else 0
            if bp > 0 and abs(bp - kp) < 1e-9:
                return bp
        except (TypeError, ValueError, IndexError):
            pass
        return None

    def detect(self, d):
        if d in self.cache:
            return self.cache[d]
        pool = self.static_pool(d)
        wanted = {R.sym(c) for c in pool}
        state = {c: {"prev_p": None, "prev_a": 0.0, "up": 0.0, "dn": 0.0,
                     "last_dir": 1, **v} for c, v in pool.items()}
        meta = {"pool_n": len(pool), "seen_pool_n": 0, "source": "book_snap_3s"}
        if not pool:
            meta["reason"] = "empty_static_pool"
            self.cache[d] = (None, meta)
            return self.cache[d]
        p = O.MKT / d / "book_snap.jsonl.gz"
        opener = gzip.open
        if not p.exists():
            p = O.MKT / d / "book_snap.jsonl"
            opener = open
        if not p.exists():
            meta["reason"] = "missing_book_snap"
            self.cache[d] = (None, meta)
            return self.cache[d]
        seen, cur_t, qualified = set(), None, []

        def finish(rows):
            rows.sort(key=lambda x: (-x["tick_amount"], -x["cum_amount"], x["code"]))
            x = rows[0]
            meta["seen_pool_n"] = len(seen)
            meta["same_t_qualifying_n"] = len(rows)
            pick = {"code": x["code"], "px": x["px"], "hm": cur_t,
                    "drop": round(pool[x["code"]]["drop"], 1),
                    "pct": round((x["px"] / pool[x["code"]]["pc"] - 1) * 100, 3),
                    "net_inflow": round((x["up"] - x["dn"]) / 1e8, 4),
                    "tick_amount": x["tick_amount"], "cum_amount": x["cum_amount"]}
            self.cache[d] = (pick, meta)
            return self.cache[d]

        with opener(p, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith('{"s":"'):
                    s0 = line[6:14]
                elif line.startswith('{"s": "'):
                    s0 = line[7:15]
                else:
                    continue
                if s0 not in wanted:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                s, t = str(r.get("s") or ""), str(r.get("t") or "")
                if t < "09:15:00":
                    continue
                if t >= "14:57:00":
                    break
                if cur_t is not None and t != cur_t and qualified:
                    return finish(qualified)
                if t != cur_t:
                    cur_t, qualified = t, []
                c = s[2:]
                st = state.get(c)
                if st is None:
                    continue
                seen.add(c)
                px = self._price(r)
                if px is None:
                    continue
                try:
                    amt = float(r.get("a") or 0)
                except (TypeError, ValueError):
                    amt = 0.0
                prev_p = st["prev_p"]
                da = max(0.0, amt - st["prev_a"])
                if da > 0:
                    if prev_p is not None:
                        if px > prev_p:
                            st["last_dir"] = 1
                        elif px < prev_p:
                            st["last_dir"] = -1
                    elif px < st["pc"]:
                        st["last_dir"] = -1
                    if st["last_dir"] > 0:
                        st["up"] += da
                    else:
                        st["dn"] += da
                st["prev_a"] = amt
                st["prev_p"] = px
                pct = (px / st["pc"] - 1) * 100
                if t >= "09:25:00" and st["up"] - st["dn"] > 0 and -2.0 <= pct <= 3.0:
                    qualified.append({"code": c, "px": px, "tick_amount": da,
                                      "cum_amount": amt, "up": st["up"], "dn": st["dn"]})
        if qualified:
            return finish(qualified)
        meta["seen_pool_n"] = len(seen)
        meta["reason"] = "no_trigger"
        self.cache[d] = (None, meta)
        return self.cache[d]
