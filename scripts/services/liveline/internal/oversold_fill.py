# -*- coding: utf-8 -*-
"""oversold_fill.py — 空仓日超跌低吸 D 信号（零 token，每日 09:42:30 跑一次）。

上线口径（用户 12/03 晚批准，回测 10/26–12/03：2.746x/胜77.3%/日均+3.54%/空仓6）：
  主链到 09:42:30 仍无过闸买入卡时，补"超跌低吸"：
    60 日跌幅≥30% + 昨日缩量止跌(|涨跌|<4%、量<20日均、非跌停)
    + 早盘 09:41 前资金净流入>0 + 09:41–10:00 涨幅[-2%,+3%] 第一根分钟 open。
  全仓，T+1 09:30–09:40:59 卖（-6%/+8%回落2%/截止，T1 watcher 盯真实持仓）。
输出：微信【买入·超跌低吸】卡 + results/_live/<D>/oversold_fill.json。
用法：python oversold_fill.py [--date D] [--dry] [--force]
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
sys.path.insert(0, str(ROOT / "scripts/utils/hermes"))


def load_day(day):
    out = {}
    p = MKT / day / "kline_day.jsonl"
    if not p.exists():
        return out
    for l in p.open(encoding="utf-8"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        out[str(r.get("symbol") or "")[2:]] = r
    return out


def load_minute(day):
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
        if act == "buy" and e.get("base_state") == "买入":
            return True   # base_state 已包含 G2 + 阴量闸；只有真实过闸主链买入卡才阻止补位
    return False


def detect(day):
    kd = load_day(day)
    mn = load_minute(day)
    days = sorted(p.name for p in MKT.glob("20??-??-??") if (p / "kline_day.jsonl").exists() and p.name <= day)
    hist = {}
    for d in days:
        for c, r in load_day(d).items():
            hist.setdefault(c, []).append((d, r))
    best = None
    best_amt = -1.0
    for c, bars in mn.items():
        if len(c) != 6 or c[0] not in "036" or c.startswith(("688", "689", "8", "4", "920")):
            continue
        series = [(d0, r) for d0, r in hist.get(c, []) if d0 < day]
        if len(series) < 25:
            continue
        last = series[-1][1]
        pc = float((kd.get(c) or {}).get("preClose") or 0)
        if pc <= 0:
            continue
        try:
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
            vols = [float(r.get("volume") or 0) for _, r in series[-21:-1] if float(r.get("volume") or 0) > 0]
            if vols and float(last.get("volume") or 0) > ST.fmean(vols):
                continue
            up = dn = 0.0
            for hm, b in bars.items():
                if hm > "09:41":
                    continue
                o2, c2 = float(b["open"]), float(b["close"])
                amt2 = float(b.get("amount") or 0)
                if c2 >= o2:
                    up += amt2
                else:
                    dn += amt2
            if up - dn <= 0:
                continue
        except (TypeError, ValueError, KeyError):
            continue
        for hm in sorted(bars):
            if not ("09:41" <= hm <= "10:00"):
                continue
            pct = (float(bars[hm]["close"]) / pc - 1) * 100
            if -2.0 <= pct <= 3.0:
                amt = float(bars[hm].get("amount") or 0)
                if amt > best_amt:
                    best_amt = amt
                    best = {"code": c, "px": float(bars[hm]["open"]), "hm": hm, "drop": round(drop, 1),
                            "pct": round(pct, 2), "net_inflow": round((up - dn) / 1e8, 2),
                            "stop": round(float(bars[hm]["open"]) * 0.94, 3),
                            "arm": round(float(bars[hm]["open"]) * 1.08, 3)}
                break
    return best


def main():
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    day = a.date
    if not (MKT / day / "index_snap.jsonl").exists():
        print(f"[超跌] {day} 非交易日或无盘口数据，退出", flush=True)
        return
    if not a.force and has_main_card(day):
        print(f"[超跌] {day} 主链已有过闸买入卡，不补位", flush=True)
        return
    pick = detect(day)
    out = LIVE / day / "oversold_fill.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"D": day, "pick": pick, "at": dt.datetime.now().isoformat(timespec="seconds")},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(pick, ensure_ascii=False), flush=True)
    if not pick:
        print(f"[超跌] {day} 无候选，不推", flush=True)
        return
    names = {}
    days = sorted(p.name for p in MKT.glob("20??-??-??") if (p / "security_master.jsonl").exists() and p.name <= day)
    if days:
        for l in (MKT / days[-1] / "security_master.jsonl").open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("code") and r.get("name"):
                names[str(r["code"])] = r["name"]
    nm = names.get(pick["code"], pick["code"])
    txt = (f"【买入·超跌低吸】{nm}（{pick['code']}）\n"
           f"60日{pick['drop']:.0f}% 深度超跌 + 昨日缩量止跌 + 早盘净流入 {pick['net_inflow']:+.2f} 亿。\n"
           f"买点 {pick['px']:.2f}（{pick['pct']:+.2f}% vs 昨收，{pick['hm']}）；"
           f"止损 {pick['stop']:.2f}（-6%）；+8%武装 {pick['arm']:.2f} 后峰值回落2% 卖；"
           f"未触发则次日 09:40:59 前卖。全仓。\n"
           f"置信40%（回测 10/26–12/03：2.746x/胜77.3%/日均+3.54%，补位6笔均+4.99%）；"
           f"失效：补位笔均转负即停用；不自信点：补位样本仅6笔、阈值样本内。")
    if a.dry:
        print("DRY:\n" + txt, flush=True)
        return
    import wx_send
    r = wx_send.send(txt, src="oversold_fill")
    print("PUSH", r, flush=True)


if __name__ == "__main__":
    main()
