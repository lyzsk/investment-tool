# -*- coding: utf-8 -*-
"""zibei_watch_asof_20261204.py — 字辈四维观察资格（只观察，不生成买入）。"""
import json
from pathlib import Path

import oversold_fill as O
import signal_granularity_replay as R

ROOT = Path(__file__).resolve().parents[3]
LIVE = ROOT / "results/_live"


class ZibeiWatch:
    def __init__(self):
        self.days = {}

    def _load(self, d):
        if d in self.days:
            return self.days[d]
        p = LIVE / d / "watch_seed.json"
        try:
            seed = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            seed = {}
        if seed.get("T") and str(seed["T"]) >= d:
            raise AssertionError(f"watch_seed未来函数 {d} T={seed['T']}")
        groups = []
        names = R.names(d)
        for z in seed.get("zibei") or []:
            mem_names = set(z.get("members_lu10") or [])
            members = {c for c, n in names.items() if n in mem_names}
            groups.append({"key": z.get("py"), "chars": z.get("chars") or [], "static": z,
                           "members": members, "member_names": mem_names})
        moods = O._read_jsonl(O.MKT / d / "mood.jsonl") if hasattr(O, "_read_jsonl") else []
        if not moods:
            p = O.MKT / d / "mood.jsonl"
            if p.exists():
                for line in p.open(encoding="utf-8", errors="replace"):
                    try:
                        moods.append(json.loads(line))
                    except ValueError:
                        pass
        moods = sorted((m for m in moods if m.get("t")), key=lambda x: x["t"])
        self.days[d] = {"groups": groups, "moods": moods, "minutes": O.load_minute(d),
                        "names": names}
        return self.days[d]

    def _avg_pct(self, d, members, t):
        z = self.days[d]
        vals = []
        for c in members:
            bars = z["minutes"].get(c) or {}
            hs = [hm for hm in bars if hm <= t[:5]]
            if not hs:
                continue
            try:
                px = float(bars[max(hs)]["close"])
                pc = float((R.dr(d).get(R.sym(c)) or {}).get("preClose") or 0)
                if pc > 0:
                    vals.append((px / pc - 1) * 100)
            except (KeyError, TypeError, ValueError):
                pass
        return sum(vals) / len(vals) if vals else None, len(vals)

    def asof(self, d, t):
        z = self._load(d)
        moods = [m for m in z["moods"] if m["t"] <= t]
        if not moods or not z["groups"]:
            return []
        cur = moods[-1]
        ups = cur.get("up") or []
        raw = []
        for g in z["groups"]:
            members, mem_names = g["members"], g["member_names"]
            gu = [u for u in ups if len(u) >= 3 and (str(u[0]) in members or str(u[1]) in mem_names)]
            recent_n = 0
            for m in moods[-3:]:
                if any(len(u) >= 3 and (str(u[0]) in members or str(u[1]) in mem_names) for u in m.get("up") or []):
                    recent_n += 1
            avg, price_n = self._avg_pct(d, members, t)
            max_board = max([int(u[2] or 0) for u in gu] or [0])
            raw.append({"group": g["key"], "chars": g["chars"], "member_n": len(members),
                        "limit_up_n": len(gu), "up_members": [str(u[1]) for u in gu],
                        "avg_pct": avg, "price_n": price_n, "recent3_active_n": recent_n,
                        "max_board": max_board, "static_sync3": (g["static"] or {}).get("sync3")})
        max_up = max([x["limit_up_n"] for x in raw] or [0])
        total_up = max(1, len(ups))
        out = []
        for x in raw:
            core = x["max_board"] >= 2 or (x["limit_up_n"] >= 2 and x["limit_up_n"] == max_up and x["limit_up_n"] / total_up >= 0.2)
            failed = []
            if x["limit_up_n"] < 2: failed.append("涨停广度<2")
            if x["avg_pct"] is None or x["avg_pct"] < 1.0: failed.append("组内均涨幅<1%或缺价")
            if x["recent3_active_n"] < 2: failed.append("持续性<2/3")
            if not core: failed.append("核心地位不足")
            out.append({"D": d, "t": t, "mood_t": cur["t"], **x, "core": core,
                        "status": "eligible_watch" if not failed else "observe_only",
                        "failed": failed, "action": "observe", "buy_allowed": False})
        return out


def audit(ds, out_path):
    w = ZibeiWatch()
    rows = []
    for d in ds:
        z = w._load(d)
        last = {}
        for m in z["moods"]:
            for r in w.asof(d, m["t"]):
                key = r["group"]
                sig = (r["status"], tuple(r["failed"]))
                if last.get(key) == sig:
                    continue
                rows.append(r)
                last[key] = sig
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return {"rows": len(rows), "eligible": sum(r["status"] == "eligible_watch" for r in rows),
            "days_with_groups": sum(bool(w._load(d)["groups"]) for d in ds), "out": str(out_path)}
