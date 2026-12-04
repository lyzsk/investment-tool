# -*- coding: utf-8 -*-
"""regime_fill.py — V7 空仓日补位检测器（零 token，每日 09:42 跑一次）。

触发：当天到 09:41 主链没有过闸买入卡（card_log 无 base_state=买入 且 bear_share≤0.5）才补位。
规则（与回测 quality_main V7 一致）：
  市况 09:41 as-of：指数均值%、5分钟斜率、涨跌家数比、涨停数、封板率、最高板 → 高潮/冰点/退潮/强/中性；
  映射：退潮/高潮=不补；冰点=Spring 或(锤子且箱底)；强=JOC 且题材热；中性=JOC 或((吞没|启明星)且题材热)；
  入场：候选按沉淀分选第 1，参考价=09:42 分钟 open；仓位=1/3。
输出：微信【买入·补位1/3】卡（含置信/失效/不自信点），并落 results/_live/<D>/regime_fill.json。
用法：python regime_fill.py [--date D] [--dry]
"""
import argparse
import datetime as dt
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"
LIVE = ROOT / "results" / "_live"
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/utils/hermes"))
import regime_fill_probe_20261203 as RP  # noqa: E402
import multi_round_20261203 as MR  # noqa: E402


def load_minute_live(day):
    """extra → minute → live 合并（禁止'有 live 就 break'）；live 09:42 时只有 live 文件。"""
    out = {}
    for fn in ("kline_minute_extra.jsonl", "kline_minute.jsonl", "kline_minute_live.jsonl"):
        p = MKT / day / fn
        if not p.exists():
            continue
        for l in p.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            s = str(r.get("symbol") or "")
            bt = str(r.get("barTime") or "")[11:16]
            if len(s) == 8 and len(bt) == 5:
                out.setdefault(s[2:], {})[bt] = r
    return out


def has_main_card(day):
    p = LIVE / day / "card_log.jsonl"
    if not p.exists():
        return False
    for l in p.open(encoding="utf-8", errors="replace"):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        g = e.get("grade")
        act = (g.get("action") if isinstance(g, dict) else None) or e.get("action")
        if act == "buy" and e.get("base_state") == "买入" and (e.get("bear_share") or 0) <= 0.5:
            return True
    return False


def prev_day(day):
    ds = sorted(p.name for p in MKT.glob("20??-??-??") if p.name < day and (p / "kline_day.jsonl").exists())
    return ds[-1] if ds else None


def detect(day, mn=None):
    kd = RP.load_day(day)
    mn = mn if mn is not None else load_minute_live(day)
    days = sorted(p.name for p in MKT.glob("20??-??-??") if (p / "kline_day.jsonl").exists() and p.name <= day)
    hist = {}
    for d in days:
        for c, r in RP.load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    lvl = MR.lvl_v2(MR.raw_feats(day, kd, mn), MR.max_board(hist, day))
    pd = prev_day(day)
    hot = RP.hot_theme_codes(pd) if pd else set()
    best = None
    for c in mn:
        if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
            continue
        f = RP.feats(hist.get(c, []), day)
        if not f:
            continue
        f["hot"] = c in hot
        if not MR.ok_base(f, lvl):
            continue
        # R4: 补位也要过早盘阴量≤50%(回测: 补位从均+0.09%→+1.88%, 整体 2.424x/胜78.9%/日均+3.10%)
        up = dn = 0.0
        for hm, b in (mn.get(c) or {}).items():
            if hm > "09:41":
                continue
            o, cl = float(b["open"]), float(b["close"])
            amt = float(b.get("amount") or 0)
            if cl >= o:
                up += amt
            else:
                dn += amt
        if (up + dn) > 0 and dn / (up + dn) > 0.50:
            continue
        sc = MR.score(f)
        if best is None or sc > best[0]:
            best = (sc, c, f)
    if not best:
        return {"D": day, "level": lvl, "pick": None}
    sc, c, f = best
    bars = mn.get(c) or {}
    ent = next((bars[hh] for hh in sorted(bars) if hh >= "09:42"), None)
    pc = float((kd.get(c) or {}).get("preClose") or 0)
    px = float(ent["open"]) if ent else None
    return {"D": day, "level": lvl, "pick": {"code": c, "sc": sc, "px": px,
            "pct": round((px / pc - 1) * 100, 2) if (px and pc) else None,
            "stop": round(px * 0.94, 3) if px else None,
            "arm": round(px * 1.08, 3) if px else None,
            "feats": {k: v for k, v in f.items() if k != "hot"}}}


def main():
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--force", action="store_true", help="跳过'已有主链卡'检查（调试用）")
    a = ap.parse_args()
    day = a.date
    if not (MKT / day / "index_snap.jsonl").exists():
        print(f"[补位] {day} 非交易日或无盘口数据，退出", flush=True)
        return
    if not a.force and has_main_card(day):
        print(f"[补位] {day} 主链已有过闸买入卡，不补位", flush=True)
        return
    res = detect(day)
    res["at"] = dt.datetime.now().isoformat(timespec="seconds")
    out = LIVE / day / "regime_fill.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False), flush=True)
    if not res.get("pick") or not res["pick"].get("px"):
        print(f"[补位] {day} 市况={res['level']} 无候选，不推", flush=True)
        return
    p = res["pick"]
    names = {}
    pd = prev_day(day)
    if pd:
        for l in (MKT / pd / "security_master.jsonl").open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("code") and r.get("name"):
                names[str(r["code"])] = r["name"]
    nm = names.get(p["code"], p["code"])
    txt = (f"【买入·补位1/3】{nm}（{p['code']}）\n"
           f"市况={res['level']}；空仓日沉淀信号（威科夫位置+蜡烛触发+题材）。\n"
           f"买点 {p['px']:.2f}（{p['pct']:+.2f}% vs 昨收）；止损 {p['stop']:.2f}（-6%）；"
           f"+8%武装 {p['arm']:.2f} 后峰值回落2% 卖；未触发则次日 09:40:59 前卖。\n"
           f"仓位=1/3（弱市补位，主链无卡才启用）。\n"
           f"置信30%（回测 n=16 胜50% 均+3.67%，补位仅4笔均+0.09%）；"
           f"失效：若补位笔均连续为负则停用；不自信点：样本内阈值、弱市胜率仅50%。")
    if a.dry:
        print("DRY:\n" + txt, flush=True)
        return
    import wx_send
    r = wx_send.send(txt, src="regime_fill")
    print("PUSH", r, flush=True)


if __name__ == "__main__":
    main()
