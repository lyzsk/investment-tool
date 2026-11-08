# -*- coding: utf-8 -*-
"""topology.py — 个股在“盘面关系网”里的边（2026-11-03 三层架构第二层）

边类型：同题材成员 / 梯队位置 / 同席位(龙虎榜) / 历史同逻辑样本。
所有字段都来自 T 日收盘后已知的 peers 查询；`as_of` = 查询的 D，禁止未来。
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "paperline" / "tools"))


def _clean_peer(code, day):
    import peers as P
    try:
        return P._clean(P.query(code, day))
    except Exception as e:   # noqa: BLE001
        return {"err": repr(e)[:200]}


@lru_cache(maxsize=128)
def edges(code: str, day: str) -> dict:
    r = _clean_peer(code, day)
    if "err" in r:
        return {"as_of": day, "code": code, "err": r["err"]}
    tl = r.get("题材 / 梯队") or {}
    theme = tl.get("题材") or {}
    same = {}
    src = "peers"
    for name, d in theme.items():
        same[name] = {
            "stage": d.get("阶段"), "wave": d.get("本波第几天"),
            "role": d.get("本票位置"), "peers": d.get("同题材 T 日其他票") or [],
        }
    if not same:   # 目标票当天没进涨停梯队(如炸板/未封)：用历史题材归属补
        try:
            import theme_life as TL
            t = TL.by_stock(r.get("name") or code, day).get("近 20 个交易日挂过的题材") or {}
            for name, d in t.items():
                lc = d.get("生命周期") or {}
                same[name] = {"stage": lc.get("阶段"), "wave": lc.get("本波第几天"),
                              "role": "未知(未进当日涨停梯队)", "peers": []}
            src = "themeof" if same else "none"
        except Exception:
            src = "none"
    seats = []
    lh = r.get("龙虎榜") or {}
    for b in (lh.get("净买前列") or [])[:5]:
        seats.append({"seat": b.get("席位"), "net_wan": b.get("净买(万)"), "style": b.get("风格")})
    hist = r.get("历史同逻辑样本") or {}
    return {
        "as_of": day, "code": code, "name": r.get("name"), "theme_source": src,
        "own_board": tl.get("本票 T 日"),
        "ladder": tl.get("全市场梯队"), "highest": tl.get("最高标"),
        "promotion": tl.get("市场晋级率"), "theme": same,
        "seats": seats,
        "history_logic": {k: {"n": (v.get("次日最高") or {}).get("n")} for k, v in hist.items()},
    }


def compact(code: str, day: str) -> dict:
    e = edges(code, day)
    return {"as_of": e["as_of"], "own_board": e.get("own_board"), "theme": e.get("theme"),
            "ladder": e.get("ladder"), "highest": e.get("highest"), "seats": e.get("seats"),
            "history_logic": e.get("history_logic"), **({"err": e["err"]} if e.get("err") else {})}


if __name__ == "__main__":
    code = sys.argv[1] if len(sys.argv) > 1 else "603533"
    day = sys.argv[2] if len(sys.argv) > 2 else "2026-11-03"
    print(json.dumps(compact(code, day), ensure_ascii=False, indent=1))
