# -*- coding: utf-8 -*-
"""asof_replay_live.py — 用「明天要部署的 signals 代码」在历史盘口上 as-of 重放，产出当时会推的买入卡。

口径：
  检测 = signals.Detector.feed（真实检测器，watch_codes(D) 真实盯盘名单，当日 book_snap 全量）；
  买入卡 = grade.action=='buy' 且 _card_state=='买入'（含 12/03 导师闸；新规则直通）
           且 (odds_gate or hold or new_rule)（复刻 run() 的 passed 闸）；
  可见 = 检测时刻 + 9 秒。
输出：results/live/asof_cards_<D>.jsonl（每行一张通过闸的买入卡事件）+ 汇总打印。
用法：python asof_replay_live.py --date 2026-12-03
      python asof_replay_live.py --start 2026-10-26 --end 2026-12-03
"""
import argparse
import contextlib
import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signals as S  # noqa: E402

LAG = 9
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")


def add9(t):
    h, m, s = [int(x) for x in t.split(":")]
    x = h * 3600 + m * 60 + s + LAG
    return f"{x // 3600:02d}:{x % 3600 // 60:02d}:{x % 60:02d}"


def one(D):
    t0 = time.time()
    S.load_yaml()
    S.load_dyn(D)
    S.load_stance(D)
    mentor = set()
    for x in FIVE:
        mentor |= S._mentor_tag_map(D, x)
    with contextlib.redirect_stdout(io.StringIO()):
        kept = S.replay(D)
    rows, cards = [], []
    for e in kept:
        c = str(e.get("code") or "")
        t = str(e.get("t") or "")
        if len(c) != 6 or not t or e.get("px") is None:
            continue
        g = e.get("grade") or {}
        act = (g.get("action") if isinstance(g, dict) else None) or e.get("action")
        row = {"D": D, "t": t, "available_t": add9(t), "code": c, "name": e.get("name") or "",
               "sig": e.get("sig"), "px": float(e["px"]),
               "new": 1 if e.get("new_rule") or e.get("shadow_rule") else 0,
               "action": act, "shadow": bool(e.get("shadow_rule"))}
        # 复刻 handle(): mentor_tag 先写，再算 card_state
        e2 = dict(e)
        e2["mentor_tag"] = c in mentor
        try:
            st = S._card_state(e2, S.cat_of(e2)[1])
        except Exception:   # noqa: BLE001
            st = None
        row["card_state"] = st
        row["mentor_tag"] = c in mentor
        passed = bool(S.odds_gate(e2)) or c in mentor or bool(e.get("new_rule"))
        row["passed"] = passed
        rows.append(row)
        if act == "buy" and st == "买入" and passed and not e.get("shadow_rule"):
            cards.append(row)
    p = ROOT / f"results/live/asof_events_{D}.jsonl"
    p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    q = ROOT / f"results/live/asof_cards_{D}.jsonl"
    q.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in cards) + "\n", encoding="utf-8")
    print(f"{D} events={len(rows)} buy_cards={len(cards)} mentor_codes={len(mentor)} "
          f"elapsed={time.time() - t0:.0f}s", flush=True)
    for x in cards[:15]:
        print(f"  CARD {x['available_t']} {x['code']} {x['name']} {x['sig']} "
              f"{'新' if x['new'] else '旧'}{'·导师' if x['mentor_tag'] else ''} {x['px']:.2f}", flush=True)
    return cards


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--start")
    ap.add_argument("--end")
    a = ap.parse_args()
    if a.date:
        one(a.date)
        return
    sys.path.insert(0, str(ROOT / "scripts/tools/research"))
    import signal_granularity_replay as R  # noqa: E402
    for d in R.days(a.start, a.end):
        try:
            one(d)
        except Exception as e:   # noqa: BLE001
            print(d, "FAIL", repr(e), flush=True)


if __name__ == "__main__":
    main()
