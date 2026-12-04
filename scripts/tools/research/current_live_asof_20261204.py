# -*- coding: utf-8 -*-
"""current_live_asof_20261204.py — 当前整套买入信号按 as-of 时间竞争回放（零 token）。

目标：回答 new_rule / 旧信号 G2+V3 / 超跌D 是否互相顶仓，而不是拼接各规则独立最优。
窗口：2026-10-26~2026-12-03；全仓单持仓；先卖 T+1 旧仓，再按可见时间竞争买入。

与 12/03 原 2.746x 留痕的关键差异：
  1) 新规则作为独立买入卡参加同一时间序列竞争；
  2) 超跌D在 09:42:30 按当时是否已有主链卡决定，不让事后全天 G2 反向优先；
  3) 超跌D只能用 09:41 及以前数据，09:42:30 可见后下一分钟收盘成交；
  4) 旧仓实际卖出时间之前出现的信号没有现金，不能成交；
  5) 阴量只用信号分钟之前已经完成的分钟，避免使用信号所在分钟的未来 close。

输出隔离：results/_replay/current_live_asof_20261204/。
注意：old 信号来自历史 signals.jsonl（11/09 前 as-of 补 grade）；new 用 3 秒盘口重建候选。
new 的全市场候选可见性仍是近似，未逐秒重放 Picker 名额，详见输出“不自信点”。
"""
import argparse
import collections
import csv
import datetime as dt
import json
import statistics as ST
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/services/liveline/internal"))
import signal_strategy_search as X  # noqa: E402
import signal_granularity_replay as R  # noqa: E402
import signals as S  # noqa: E402
import oversold_fill as O  # noqa: E402
from oversold_continuous_asof_20261204 import ContinuousOversold  # noqa: E402
from regime_timeline_asof_20261204 import RegimeTimeline  # noqa: E402

START = "2026-10-26"
END = "2026-12-03"
SPLIT = "2026-11-09"
FIVE = ("liuyiqing", "zhiyingjuexin", "lianghuaxiaohao", "zuoshoudeirong", "xingjianye")
OUT = ROOT / "results/_replay/current_live_asof_20261204"
DELIVERY_MODE = "sim9s"
D_DECIDE = "09:42:30"


def percentile(vals, q):
    xs = sorted(vals)
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def agg(rets):
    if not rets:
        return {"n": 0}
    return {"n": len(rets), "win": round(sum(x > 0 for x in rets) / len(rets) * 100, 2),
            "avg": round(ST.fmean(rets), 3), "med": round(ST.median(rets), 3),
            "p10": round(percentile(rets, 0.1), 3), "worst": round(min(rets), 3),
            "best": round(max(rets), 3)}


def load_event_cache():
    """复用 12/03 已生成的统一 3 秒新旧事件，避免重复扫全市场盘口。"""
    p = ROOT / "results/live/signal_strategy_events_20261203.jsonl"
    grouped = {}
    with p.open(encoding="utf-8") as fh:
        for line in fh:
            e = json.loads(line)
            grouped.setdefault(e["D"], []).append(e)
    R._EVENTS.update(grouped)


def _secs(t):
    return int(t[:2]) * 3600 + int(t[3:5]) * 60 + int(t[6:8] if len(t) >= 8 else 0)


def load_delivery(d):
    """实际push_log优先；假想信号用同时段实际上送延迟估计，明确标estimated。"""
    p = R.LIVE / d / "push_log.jsonl"
    exact, lags = {}, []
    if p.exists():
        for line in p.open(encoding="utf-8", errors="replace"):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            pt = str(rec.get("t") or "")
            for order, e in enumerate(rec.get("signals") or []):
                key = (str(e.get("code")), str(e.get("sig")), str(e.get("t")))
                if not all(key) or not pt:
                    continue
                exact[key] = (pt, order)
                lag = max(0, _secs(pt) - _secs(key[2]))
                lags.append((key[2], lag))

    def apply(e):
        if DELIVERY_MODE != "actual":
            e.setdefault("arrival_source", "sim9s")
            e.setdefault("arrival_pos", 0)
            return e
        key = (str(e.get("code")), str(e.get("sig")), str(e.get("t")))
        if key in exact:
            e["available_t"], e["arrival_pos"] = exact[key]
            e["arrival_source"] = "push_log"
            return e
        near = sorted(lags, key=lambda x: abs(_secs(x[0]) - _secs(key[2])))[:5]
        lag = int(ST.median([x[1] for x in near])) if near else R.VISIBLE_LAG_S
        e["available_t"] = R.add_seconds(e["t"], lag)
        e["arrival_pos"] = 999
        e["arrival_source"] = "estimated_local_lag" if near else "sim9s_no_push_log"
        return e
    return apply


def arrival_key(e):
    return (e["available_t"], e.get("arrival_pos", 0), e["code"], -int(e.get("new") or 0), e["sig"])


def raw_old_cards(d):
    """旧信号 base_state=买入 的全集；odds 只影响买入，不影响实盘 has_main_card 阻止补位。"""
    S.load_stance(d)
    out = []
    ambiguous = S._ambiguous_local_codes(d)
    p = R.LIVE / d / "signals.jsonl"
    if not p.exists():
        return out
    for line in p.open(encoding="utf-8", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        c, raw_t = str(e.get("code") or ""), str(e.get("t") or "")
        if raw_t < R.EVENT_START or raw_t >= R.EVENT_END or len(c) != 6 or c[:2] in ("11", "12"):
            continue
        if not isinstance(e.get("grade"), dict):
            e = R.regrade_old(d, e) or {}
        if ((e.get("grade") or {}).get("action") != "buy" or e.get("shadow_rule")
                or e.get("new_rule") or c in ambiguous or not e.get("t") or not e.get("px")):
            continue
        # 先计算 G2/阴量之前的 base_state；历史字段不能代替当前回放的 as-of 重算。
        e["mentor_tag"], e["theme_n"], e["bear_share"], e["regime"] = None, 0, None, "missing"
        try:
            if S._card_state(e, S.cat_of(e)[1]) != "买入":
                continue
            odds_ok = bool(S.odds_gate(e))
        except Exception:
            continue
        out.append({"D": d, "t": e["t"], "available_t": R.add_seconds(e["t"], R.VISIBLE_LAG_S),
                    "code": c, "name": e.get("name") or R.names(d).get(c, c), "sig": e["sig"],
                    "px": float(e["px"]), "new": 0, "kind": "old", "odds_ok": odds_ok,
                    "source": "old_regraded" if e.get("regraded") else "old_signals"})
    return out


def pct_vs_prev(d, code, px):
    try:
        pc = float((R.dr(d).get(R.sym(code)) or {}).get("preClose") or 0)
        return (px / pc - 1) * 100 if pc > 0 else None
    except (TypeError, ValueError):
        return None


def main_regime_ok(e, mode):
    r = e.get("regime") or {}
    stage = r.get("stage")
    mode = "full" if mode is True else mode
    if mode in ("weak", "full") and stage == "权重护盘/个股弱":
        return False
    if mode == "global" and r.get("global_risk") == "暴跌" and not r.get("repair_confirmed"):
        return False
    if mode in ("retreat", "full") and stage == "退潮/风险释放":
        return False
    # 高潮/强修复只执行09:41后第一笔过闸主链；结构市保持原主链口径。
    if mode in ("climax", "full") and stage == "高潮/高标抱团" and e.get("available_t", "") < "09:41:00":
        return False
    return True


def dip_regime_blocked(mode, regime):
    mode = "full" if mode is True else mode
    return mode in ("dip", "full") and regime["stage"] != "退潮/风险释放"


def ensure_code_minutes(d, code):
    """统一事件预载不含全市场超跌候选；补位买入和次日卖出都必须补分钟线。"""
    bars = O.load_minute(d).get(str(code)) or {}
    if not bars:
        raise RuntimeError(f"missing oversold minute bars {d} {code}")
    R.mn(d)[R.sym(code)] = bars


def window_high(d, pos):
    ensure_code_minutes(d, pos["code"])
    vals = []
    for hm, b in (R.mn(d).get(R.sym(pos["code"])) or {}).items():
        if "09:30" <= hm <= "09:40":
            try:
                v = float(b.get("high") or 0)
                if v > 0:
                    vals.append(v)
            except (TypeError, ValueError):
                pass
    return max(vals) if vals else None


class DayData:
    def __init__(self, ds, need_dip=True):
        self.tags = {d: set().union(*[R.tags(d, x) for x in FIVE]) for d in ds}
        self.theme = {}
        for d in ds:
            p = R.LIVE / d / "card_log.jsonl"
            if not p.exists():
                continue
            for line in p.open(encoding="utf-8", errors="replace"):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                self.theme[(d, str(e.get("code")), str(e.get("t")))] = e.get("theme_n") or 0
        self.raw_old = {d: raw_old_cards(d) for d in ds}
        self.delivery = {d: load_delivery(d) for d in ds}
        self.bear = {}
        self.dip = {}
        self.continuous = ContinuousOversold(END) if need_dip else None
        self.dip_cont_meta = {}
        self.flow_days = {}
        self.flow_cache = {}

    def active_flow(self, d, e):
        """主动买卖量×分钟VWAP的历史代理；只用信号前已完成分钟，非东财主力净额。"""
        key = (d, e["code"], e["t"])
        if key in self.flow_cache:
            return self.flow_cache[key]
        if d not in self.flow_days:
            rows = collections.defaultdict(list)
            p = R.MKT / d / "tick_flow.jsonl"
            if p.exists():
                for line in p.open(encoding="utf-8", errors="replace"):
                    try:
                        r = json.loads(line)
                        hm = str(r.get("barTime") or "")[11:16]
                        c = str(r.get("symbol") or "")[2:]
                        bars = (R.mn(d).get(str(r.get("symbol") or "")) or {})
                        b = bars.get(hm) or {}
                        vwap = float(b["amount"]) / float(b["volume"])
                        signed = int(r.get("buyVol") or 0) - int(r.get("sellVol") or 0)
                        gross = int(r.get("buyVol") or 0) + int(r.get("sellVol") or 0)
                        rows[c].append((hm, signed * vwap, gross * vwap))
                    except (ValueError, TypeError, KeyError, ZeroDivisionError):
                        continue
            for c in rows:
                rows[c].sort()
            self.flow_days[d] = rows
        rows = [x for x in self.flow_days[d].get(e["code"], []) if x[0] < e["t"][:5]]
        net = sum(x[1] for x in rows)
        gross = sum(x[2] for x in rows)
        out = {"n": len(rows), "net": net, "recent3": sum(x[1] for x in rows[-3:]),
               "ratio": net / gross if gross > 0 else None}
        self.flow_cache[key] = out
        return out

    def old_g2_ok(self, d, e):
        key = (d, e["code"], e["t"])
        if key not in self.bear:
            up = dn = 0.0
            # live St.bear_share 在分钟切换时才结算上一分钟；信号所在分钟尚未计入。
            for hm, b in (R.mn(d).get(R.sym(e["code"])) or {}).items():
                if hm >= e["t"][:5]:
                    continue
                try:
                    op, cl = float(b["open"]), float(b["close"])
                    amt = float(b.get("amount") or 0)
                except (TypeError, ValueError, KeyError):
                    continue
                if cl >= op:
                    up += amt
                else:
                    dn += amt
            self.bear[key] = dn / (up + dn) if up + dn > 0 else 0.0
        mentor = e["code"] in self.tags[d]
        theme_n = self.theme.get((d, e["code"], e["t"])) or 0
        return (mentor or theme_n >= S.G2_THEME_MIN) and self.bear[key] <= S.CARD_BEAR_MAX

    def oversold(self, d):
        """09:42:30 只能看到 09:41；detect 其余日线/资金条件复用当前上线实现。"""
        if d in self.dip:
            return self.dip[d]
        original = O.load_minute
        try:
            def asof_minutes(day):
                return {c: {hm: b for hm, b in bars.items() if hm <= "09:41"}
                        for c, bars in original(day).items()}
            O.load_minute = asof_minutes
            pick = O.detect(d)
        finally:
            O.load_minute = original
        if pick:
            assert pick["hm"] == "09:41", (d, pick)
        self.dip[d] = pick
        return pick

    def oversold_continuous(self, d):
        pick, meta = self.continuous.detect(d)
        self.dip_cont_meta[d] = meta
        if pick:
            ensure_code_minutes(d, pick["code"])
        return pick

    def candidates(self, d, include_new=True, dip_mode="fixed", regime=None, route=False):
        rows = []
        for e in self.raw_old[d]:
            if self.old_g2_ok(d, e):
                rows.append(dict(e, dip_block=True))
        if include_new:
            for e0 in R.events(d, END):
                if e0.get("new"):
                    rows.append(dict(e0, kind="new", odds_ok=True, dip_block=True))
        if regime:
            for e in rows:
                e["regime"] = regime.asof(d, e["t"])
            if route:
                rows = [e for e in rows if main_regime_ok(e, route)]
        rows = [self.delivery[d](e) for e in rows]
        rows.sort(key=arrival_key)
        blockers, dip_status, dip = [], "disabled", None
        if dip_mode == "fixed":
            blockers = [e for e in rows if e.get("dip_block") and e["t"] <= D_DECIDE]
            if blockers:
                b = blockers[0]
                dip_status = f"blocked:{b['kind']}:{b['sig']}:{b['code']}:{b['t']}"
            else:
                dip = self.oversold(d)
                dreg = regime.asof(d, D_DECIDE) if regime and dip else None
                if dip and dip_regime_blocked(route, dreg):
                    dip_status = f"regime_block:{dreg['stage']}"
                    dip = None
                if dip:
                    dip_status = f"candidate:{dip['code']}:{D_DECIDE}" + (f":{dreg['stage']}" if dreg else "")
                    ensure_code_minutes(d, dip["code"])
                    rows.append({"D": d, "t": D_DECIDE, "available_t": D_DECIDE,
                                 "code": dip["code"], "name": R.names(d).get(dip["code"], dip["code"]),
                                 "sig": "OVERSOLD_D", "px": dip["px"], "new": 0, "kind": "oversold",
                                 "odds_ok": True, "dip_block": False, "source": "oversold_live_0942_asof",
                                 "regime": dreg, "drop": dip["drop"], "net_inflow": dip["net_inflow"]})
                elif not dip_status.startswith("regime_block:"):
                    dip_status = "no_candidate"
        elif dip_mode == "continuous":
            dip = self.oversold_continuous(d)
            dreg = regime.asof(d, dip["hm"]) if regime and dip else None
            if dip and dip_regime_blocked(route, dreg):
                dip_status = f"regime_block:{dreg['stage']}"
                dip = None
            if dip:
                blockers = [e for e in rows if e.get("dip_block") and e["t"] <= dip["hm"]]
                if blockers:
                    b = blockers[0]
                    dip_status = f"canceled:{b['kind']}:{b['sig']}:{b['code']}:{b['t']}:before_D:{dip['hm']}"
                else:
                    available = R.add_seconds(dip["hm"], R.VISIBLE_LAG_S)
                    dip_status = f"candidate:{dip['code']}:{dip['hm']}" + (f":{dreg['stage']}" if dreg else "")
                    rows.append({"D": d, "t": dip["hm"], "available_t": available,
                                 "code": dip["code"], "name": R.names(d).get(dip["code"], dip["code"]),
                                 "sig": "OVERSOLD_D", "px": dip["px"], "new": 0, "kind": "oversold",
                                 "odds_ok": True, "dip_block": False, "source": "oversold_continuous_book3s",
                                 "regime": dreg, "drop": dip["drop"], "net_inflow": dip["net_inflow"]})
            elif not dip_status.startswith("regime_block:"):
                dip_status = "no_trigger"
        rows = [self.delivery[d](e) for e in rows]
        rows.sort(key=arrival_key)
        return rows, dip_status, blockers


def simulate(ds, data, include_new=True, dip_mode="fixed", regime=None, route=False, execution=None, flow_rule=None, cell_rule=None):
    cash, pos = 100000.0, None
    rows, decisions, curve = [], [], []
    final_pre_buy = None
    for i, d in enumerate(ds):
        after = "09:30:00"
        sell_info = None
        if pos:
            ensure_code_minutes(d, pos["code"])
            sp = X.sell_plan(d, {"code": pos["code"], "buy_px": pos["buy_px"], "sell_end": "09:40"})
            net = (sp["sell_px"] * (1 - R.FEE) / (pos["buy_px"] * (1 + R.FEE)) - 1) * 100
            cash += pos["qty"] * sp["sell_px"] * (1 - R.FEE)
            wh = window_high(d, pos)
            sell_pc = pct_vs_prev(d, pos["code"], sp["sell_px"])
            rows.append({**pos, "sell_date": d, **sp, "ret_net": net, "equity": cash,
                         "window_high": wh, "sell_pct_prev": sell_pc, "status": "closed"})
            sell_info = {"sell_t": sp["available"], "why": sp["why"]}
            after = sp["available"]
            pos = None
        candidates, dip_status, blockers = data.candidates(d, include_new, dip_mode, regime, route)
        bought = False
        skip = collections.Counter()
        chosen = None
        for e in candidates:
            if not e.get("odds_ok"):
                skip["odds_gate"] += 1
                continue
            if cell_rule:
                r = e.get("regime") or {}
                bear = data.bear.get((d, e["code"], e["t"]))
                gz = (r.get("idx") or {}).get("sz399303")
                blocked = (
                    cell_rule == "bear_low" and bear is not None and bear < 0.30
                    or cell_rule == "high_bear" and bear is not None and bear < 0.30 and (r.get("max_board") or 0) >= 4
                    or cell_rule == "hot_strong" and (r.get("seal") or 0) >= 80 and gz is not None and gz >= 1
                    or cell_rule == "s3" and e.get("sig") == "S3"
                    or cell_rule == "high_gz" and (r.get("max_board") or 0) >= 4 and gz is not None and gz >= 1
                )
                if blocked:
                    skip["cell_gate"] += 1
                    continue
            f, why = R.next_fill(d, e)
            if not f:
                skip[why] += 1
                continue
            # 比较实际成交时刻与现金可用时刻，而不是错误地比较信号送达时刻。
            # 例：09:25信号→09:30分钟收盘买；旧仓09:30已卖，则该笔可执行。
            fill_available = f["buy_bar"] + ":59"
            if fill_available < after:
                skip["cash_not_available"] += 1
                continue
            delivery_lag_s = max(0, _secs(e["available_t"]) - _secs(e["t"]))
            slippage_pct = (f["buy_px"] / e["px"] - 1) * 100 if e.get("px") else None
            flow = data.active_flow(d, e) if flow_rule else None
            if flow_rule:
                if not flow["n"]:
                    skip["flow_missing"] += 1
                    continue
                if flow_rule.get("cum") and flow["net"] <= 0:
                    skip["cum_flow_nonpositive"] += 1
                    continue
                if flow_rule.get("recent") and flow["recent3"] <= 0:
                    skip["recent3_flow_nonpositive"] += 1
                    continue
                if flow_rule.get("ratio") is not None and (flow["ratio"] is None or flow["ratio"] <= flow_rule["ratio"]):
                    skip["flow_ratio"] += 1
                    continue
            if execution:
                if execution.get("lag_max") is not None and delivery_lag_s > execution["lag_max"]:
                    skip["delivery_lag"] += 1
                    continue
                if execution.get("slip_max") is not None and (slippage_pct is None or slippage_pct > execution["slip_max"]):
                    skip["slippage"] += 1
                    continue
            qty = int(cash / (f["buy_px"] * 100)) * 100
            if qty < 100:
                skip["qty_lt_100"] += 1
                continue
            if i == len(ds) - 1:
                final_pre_buy = cash
            cash -= qty * f["buy_px"] * (1 + R.FEE)
            later = [f"{x['kind']}:{x['sig']}:{x['code']}:{x['available_t']}"
                     for x in candidates if x is not e and x["available_t"] >= e["available_t"] and x.get("odds_ok")]
            pos = {"buy_date": d, "code": e["code"], "name": e["name"], "sig": e["sig"],
                   "new": int(e.get("new") or 0), "kind": e["kind"], "source": e["source"],
                   "regime": e.get("regime"), "arrival_source": e.get("arrival_source"),
                   "signal_t": e["t"], "available_t": e["available_t"], "signal_px": e["px"],
                   **f, "fill_available": fill_available, "delivery_lag_s": delivery_lag_s,
                   "slippage_pct": slippage_pct, "active_flow_proxy": flow,
                   "buy_pct_prev": pct_vs_prev(d, e["code"], f["buy_px"]),
                   "qty": qty, "sell_end": "09:40", "dip_status": dip_status,
                   "later_candidates": later}
            chosen = {"time": e["available_t"], "kind": e["kind"], "sig": e["sig"],
                      "code": e["code"], "name": e["name"], "buy_bar": f["buy_bar"],
                      "buy_px": f["buy_px"], "regime": (e.get("regime") or {}).get("stage"),
                      "later_n": len(later), "later": later}
            bought = True
            break
        decisions.append({"D": d, "sell_old": sell_info, "cash_available": after,
                          "dip": dip_status, "pre_d_blockers": [
                              f"{e['kind']}:{e['sig']}:{e['code']}:{e['t']}" for e in blockers],
                          "chosen": chosen, "later_suppressed": chosen["later"] if chosen else [],
                          "skips": dict(skip), "candidate_n": len(candidates)})
        if not bought:
            curve.append((d, cash))
        else:
            close = float((R.dr(d).get(R.sym(pos["code"])) or {}).get("close") or 0)
            if close <= 0:
                raise RuntimeError(f"missing close {d} {pos['code']}")
            curve.append((d, cash + pos["qty"] * close))
    if pos:
        d = ds[-1]
        close = float((R.dr(d).get(R.sym(pos["code"])) or {}).get("close") or 0)
        if close <= 0:
            raise RuntimeError(f"missing final close {pos['code']}")
        equity = cash + pos["qty"] * close
        rows.append({**pos, "sell_date": "待下一交易日", "sell_px": close, "sell_t": "待卖",
                     "available": "", "why": "持仓中", "ret_net": (close / pos["buy_px"] / (1 + R.FEE) - 1) * 100,
                     "window_high": None, "sell_pct_prev": pct_vs_prev(d, pos["code"], close),
                     "equity": equity, "status": "open"})
    else:
        equity = cash
    closed = [r for r in rows if r["status"] == "closed"]
    rets = [r["ret_net"] for r in closed]
    stats = agg(rets)
    stats.update({"mult": round(equity / 100000, 4),
                  "closed_mult": round((final_pre_buy if final_pre_buy is not None else equity) / 100000, 4),
                  "daily": round(((equity / 100000) ** (1 / len(ds)) - 1) * 100, 3),
                  "open": len(rows) - len(closed),
                  "empty": sum(not x["chosen"] for x in decisions),
                  "early": agg([r["ret_net"] for r in closed if r["buy_date"] < SPLIT]),
                  "late": agg([r["ret_net"] for r in closed if r["buy_date"] >= SPLIT]),
                  "by_kind": {k: agg([r["ret_net"] for r in closed if r["kind"] == k])
                              for k in ("old", "new", "oversold")}})
    stages = sorted({(r.get("regime") or {}).get("stage") for r in closed if (r.get("regime") or {}).get("stage")})
    stats["by_regime"] = {stage: agg([r["ret_net"] for r in closed
                                      if (r.get("regime") or {}).get("stage") == stage]) for stage in stages}
    interactions = {
        "new_then_later_old": sum(bool(x["chosen"]) and x["chosen"]["kind"] == "new"
                                  and any(z.startswith("old:") for z in x["later_suppressed"]) for x in decisions),
        "oversold_then_later_main": sum(bool(x["chosen"]) and x["chosen"]["kind"] == "oversold"
                                        and bool(x["later_suppressed"]) for x in decisions),
        "dip_blocked_by_new": sum(x["dip"].startswith(("blocked:new:", "canceled:new:")) for x in decisions),
        "dip_blocked_by_old": sum(x["dip"].startswith(("blocked:old:", "canceled:old:")) for x in decisions),
    }
    stats["interactions"] = interactions
    return {"stats": stats, "rows": rows, "decisions": decisions, "curve": curve, "equity": equity}


def write_outputs(results, original, data):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps({
        "window": [START, END], "as_of": "signal visible + next-minute close; T+1 sell 09:30~09:40:59",
        "fee_each_side": R.FEE, "stop": 6.0, "delivery_mode": DELIVERY_MODE, "original_2746_reference": original,
        "continuous_dip_definition": "09:15起3S状态；09:25起成交额增量按价格方向计阴/阳；首次方向成交额差代理>0且涨幅[-2,+3]；无10:00截止；代理≠主动净买额",
        "continuous_dip_data": data.dip_cont_meta,
        "variants": {k: v["stats"] for k, v in results.items()},
        "limitations": [
            "11/09前旧信号grade为as-of补算，不等于真实历史微信推送",
            "new规则用3秒盘口全市场候选重建，未逐秒重放Picker名额，可能高估可见性",
            "分钟卖出无法知道分钟内部高低先后；同分钟止盈止损按X.sell_plan保守口径",
            "原2.746x是12/03留痕，不是本驱动重算值；其G2全天优先和超跌买价口径与实盘as-of不同",
            "连续D只使用历史book_snap实际覆盖的候选，不用分钟线冒充3S；每日pool_n/seen_pool_n见continuous_dip_data",
            "regime阶段阈值沿用market_regime.py；mood/index缺失时quality=partial，不用收盘theme_board补齐",
        ]}, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, res in results.items():
        (OUT / f"{name}_decisions.json").write_text(json.dumps(res["decisions"], ensure_ascii=False, indent=1), encoding="utf-8")
        fields = sorted({k for r in res["rows"] for k in r if k != "later_candidates"})
        with (OUT / f"{name}_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(res["rows"])
    cur = results["continuous_current"]
    md = ["# 连续超跌D与当前整套信号 as-of 竞争回放（10/26–12/03）", "",
          "> 零 token；全仓单持仓；先卖旧仓，再按信号可见时间竞争；买卖各0.1%；固定-6%。",
          f"> 送达口径：{DELIVERY_MODE}；actual=push_log优先，假想信号标estimated_local_lag。",
          "> 第一步只替换旧一次性D→09:15起连续3S D，其它规则不变；第二步在连续D上做新规则/D消融。",
          "> 买价=信号可见后下一根可用分钟收盘；连续D竞价只更新状态，09:25起有成交额才允许触发。", "",
          "## 汇总", "",
          "| 版本 | 倍数(含未卖) | 剔除未卖 | n | 胜率 | 均值 | 中位 | P10 | 最差 | 最好 | 日均 | 空仓 | 前段n/均 | 后段n/均 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    md.append(f"| 原2.746x留痕（不同优先级口径） | {original['mult']:.3f}x | — | {original['n']} | {original['win']:.1f}% | — | — | — | — | — | {original['daily']:.2f}% | {original['empty']} | — | — |")
    labels = {"fixed_current": "旧一次性D·当前整套",
              "continuous_current": "新连续D·当前整套",
              "continuous_without_new": "新连续D·拿掉新规则",
              "continuous_without_dip": "拿掉超跌D",
              "fixed_without_new": "旧一次性D·拿掉新规则(反例核查)",
              "regime_label": "3A统一regime标签(不改方向)",
              "regime_route": "3B完整regime路由",
              "regime_weak_only": "仅拦权重护盘/个股弱主链",
              "regime_retreat_main_ban": "仅退潮禁主链",
              "regime_dip_retreat_only": "仅D限退潮",
              "regime_climax0941": "仅高潮主链限09:41后"}
    for name, res in results.items():
        s = res["stats"]
        md.append(f"| {labels[name]} | {s['mult']:.3f}x | {s['closed_mult']:.3f}x | {s['n']} | {s.get('win', 0):.1f}% | {s.get('avg', 0):+.2f}% | {s.get('med', 0):+.2f}% | {s.get('p10', 0):+.2f}% | {s.get('worst', 0):+.2f}% | {s.get('best', 0):+.2f}% | {s['daily']:+.2f}% | {s['empty']} | {s['early'].get('n', 0)}/{s['early'].get('avg', 0):+.2f}% | {s['late'].get('n', 0)}/{s['late'].get('avg', 0):+.2f}% |")
    fixed_dec = {x["D"]: x for x in results["fixed_current"]["decisions"]}
    def choice_sig(x):
        c = x.get("chosen")
        return (c["kind"], c["sig"], c["code"]) if c else None
    changed = [x["D"] for x in cur["decisions"] if choice_sig(x) != choice_sig(fixed_dec[x["D"]])]
    md += ["", "## 第一步：只把旧一次性D换成连续D", "",
           f"- 倍数：{results['fixed_current']['stats']['mult']:.3f}x → {cur['stats']['mult']:.3f}x。",
           f"- 每日实际买入发生改变：{len(changed)}/{len(cur['decisions'])} 日：{'、'.join(changed)}。", "",
           "## 第二步：信号互相顶（新连续D·当前整套）", "", "```json",
           json.dumps(cur["stats"]["interactions"], ensure_ascii=False, indent=1), "```", "",
           "## 第三步：统一regime后再加路由", "",
           "- 3A仅打标签的成交签名已断言与连续D基线完全一致。",
           f"- 3B加主链/超跌路由：{cur['stats']['mult']:.3f}x → {results['regime_route']['stats']['mult']:.3f}x。",
           "- 路由规则：权重护盘/个股弱与退潮禁主链；高潮主链09:41后才可执行；结构市保持原主链；超跌D只在退潮/风险释放允许。",
           "- 外围仅进入regime证据和风险标签，本轮未独立改买卖方向。", "",
           "### 3A标签后的分市况成交（未路由）", "", "```json",
           json.dumps(results["regime_label"]["stats"]["by_regime"], ensure_ascii=False, indent=1), "```", "",
           "## 每日选择与后续被顶候选", "",
           "| 日期 | 旧仓可用现金 | 超跌D状态 | 实际买入 | 后续被顶数 | 后续候选 |", "|---|---|---|---|---:|---|"]
    for d in cur["decisions"]:
        c = d["chosen"]
        chosen = f"{c['kind']} {c['sig']} {c['name']}({c['code']}) {c['time']}→{c['buy_bar']}" if c else "空仓"
        md.append(f"| {d['D']} | {d['cash_available']} | {d['dip']} | {chosen} | {len(d['later_suppressed'])} | {'；'.join(d['later_suppressed'][:6])} |")
    md += ["", "## 新连续D·当前整套逐笔", "",
           "| 买入日 | 卖出日 | 股票 | 信号 | 类别 | 信号→可见→买入 | 买入价(vs昨收) | 卖出时间 | 卖出价(vs昨收) | 窗口最高 | 收益% | 资金 | 卖法 |",
           "|---|---|---|---|---|---|---:|---|---:|---:|---:|---:|---|"]
    for r in cur["rows"]:
        bp = f"{r['buy_px']:.3f} ({r['buy_pct_prev']:+.2f}%)" if r.get("buy_pct_prev") is not None else f"{r['buy_px']:.3f}"
        sp = f"{r['sell_px']:.3f} ({r['sell_pct_prev']:+.2f}%)" if r.get("sell_pct_prev") is not None else f"{r['sell_px']:.3f}"
        wh = f"{r['window_high']:.3f}" if r.get("window_high") else "—"
        md.append(f"| {r['buy_date']} | {r['sell_date']} | {r['name']}({r['code']}) | {r['sig']} | {r['kind']} | {r['signal_t']}→{r['available_t']}→{r['buy_bar']} | {bp} | {r['sell_t']} | {sp} | {wh} | {r['ret_net']:+.2f}% | {r['equity']:.0f} | {r['why']} |")
    md += ["", "## 不自信点", "",
           "- new 规则为3秒盘口全市场候选重建，未逐秒重放 Picker 名额；可能高估实盘可见性。",
           "- 11/09 前旧信号 grade 是 as-of 补算，不是历史真实推送。",
           "- 原2.746x仅作留痕对照；本结果才用于看当前规则互相顶仓，二者不可直接当同口径增量。",
           "- 连续D只使用历史book_snap实际覆盖的静态候选，不用分钟线冒充3S；pool_n/seen_pool_n在summary.json逐日列出。",
           "- 连续D的净流入是3秒成交额增量的价格方向额，不是交易所真实主动买卖资金。",
           "- 12/03未卖持仓按当日收盘估值，倍数含浮盈；剔除未卖列另算。"]
    (OUT / "report.md").write_text("\n".join(md), encoding="utf-8")
    assert (OUT / "summary.json").stat().st_size > 100
    assert (OUT / "continuous_current_trades.csv").stat().st_size > 10
    assert (OUT / "report.md").stat().st_size > 100


def main():
    global OUT, DELIVERY_MODE
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=START)
    ap.add_argument("--end", default=END)
    ap.add_argument("--delivery", choices=("sim9s", "actual"), default="sim9s")
    ap.add_argument("--out-name", default="current_live_asof_20261204")
    ap.add_argument("--old-only", action="store_true")
    ap.add_argument("--old-routes", action="store_true")
    ap.add_argument("--old-execution", action="store_true")
    ap.add_argument("--old-flow", action="store_true")
    ap.add_argument("--old-cells", action="store_true")
    a = ap.parse_args()
    DELIVERY_MODE = a.delivery
    OUT = ROOT / "results/_replay" / a.out_name
    R.EVENT_START, R.EVENT_END, R.NEW_END = "09:30:00", "14:57:00", "14:56:59"
    R.ALL_DAY_NEW, R.VISIBLE_LAG_S = True, 9
    X.FIXED_SELL_END = "09:40"
    ds = R.days(a.start, a.end)
    assert ds and ds[0] == a.start and ds[-1] == a.end, ds
    R.prepare(ds, END)
    load_event_cache()
    if a.old_only:
        data = DayData(ds, need_dip=False)
        res = simulate(ds, data, include_new=False, dip_mode="none")
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "old_only_summary.json").write_text(json.dumps({"delivery_mode": DELIVERY_MODE, "stats": res["stats"]}, ensure_ascii=False, indent=1), encoding="utf-8")
        (OUT / "old_only_decisions.json").write_text(json.dumps(res["decisions"], ensure_ascii=False, indent=1), encoding="utf-8")
        fields = sorted({k for r in res["rows"] for k in r if k != "later_candidates"})
        with (OUT / "old_only_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader(); w.writerows(res["rows"])
        print(json.dumps({"out": str(OUT), "old_only": res["stats"]}, ensure_ascii=False), flush=True)
        return
    if a.old_cells:
        data = DayData(ds, need_dip=False)
        regime = RegimeTimeline()
        jobs = {"cell_base": None, "block_bear_low": "bear_low", "block_high_bear": "high_bear",
                "block_hot_strong": "hot_strong", "block_s3": "s3", "block_high_gz": "high_gz"}
        results = {k: simulate(ds, data, include_new=False, dip_mode="none", regime=regime, route=False, cell_rule=job) for k, job in jobs.items()}
        assert abs(results["cell_base"]["stats"]["mult"] - 2.0943) < 0.0002, results["cell_base"]["stats"]
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "old_cells_summary.json").write_text(json.dumps({k: v["stats"] for k, v in results.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
        for name, res in results.items():
            (OUT / f"{name}_decisions.json").write_text(json.dumps(res["decisions"], ensure_ascii=False, indent=1), encoding="utf-8")
            fields = sorted({k for r in res["rows"] for k in r if k != "later_candidates"})
            with (OUT / f"{name}_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
                w.writeheader(); w.writerows(res["rows"])
        print(json.dumps({"out": str(OUT), "old_cells": {k: v["stats"] for k, v in results.items()}}, ensure_ascii=False), flush=True)
        return
    if a.old_flow:
        data = DayData(ds, need_dip=False)
        jobs = {"flow_base": None, "cum_positive": {"cum": 1}, "recent3_positive": {"recent": 1},
                "cum_and_recent3": {"cum": 1, "recent": 1}, "cum_ratio5": {"ratio": 0.05}}
        results = {k: simulate(ds, data, include_new=False, dip_mode="none", flow_rule=job) for k, job in jobs.items()}
        assert abs(results["flow_base"]["stats"]["mult"] - 2.0943) < 0.0002, results["flow_base"]["stats"]
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "old_flow_proxy_summary.json").write_text(json.dumps({k: v["stats"] for k, v in results.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
        for name, res in results.items():
            (OUT / f"{name}_decisions.json").write_text(json.dumps(res["decisions"], ensure_ascii=False, indent=1), encoding="utf-8")
            fields = sorted({k for r in res["rows"] for k in r if k != "later_candidates"})
            with (OUT / f"{name}_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
                w.writeheader(); w.writerows(res["rows"])
        print(json.dumps({"out": str(OUT), "old_flow_proxy": {k: v["stats"] for k, v in results.items()}}, ensure_ascii=False), flush=True)
        return
    if a.old_execution:
        data = DayData(ds, need_dip=False)
        jobs = {
            "exec_base": None,
            "lag60": {"lag_max": 60}, "lag90": {"lag_max": 90}, "lag120": {"lag_max": 120},
            "slip05": {"slip_max": 0.5}, "slip10": {"slip_max": 1.0}, "slip20": {"slip_max": 2.0},
            "lag60_slip05": {"lag_max": 60, "slip_max": 0.5},
        }
        results = {k: simulate(ds, data, include_new=False, dip_mode="none", execution=job) for k, job in jobs.items()}
        assert abs(results["exec_base"]["stats"]["mult"] - 2.0943) < 0.0002, results["exec_base"]["stats"]
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "old_execution_summary.json").write_text(json.dumps({k: v["stats"] for k, v in results.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
        for name, res in results.items():
            (OUT / f"{name}_decisions.json").write_text(json.dumps(res["decisions"], ensure_ascii=False, indent=1), encoding="utf-8")
            fields = sorted({k for r in res["rows"] for k in r if k != "later_candidates"})
            with (OUT / f"{name}_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
                w.writeheader(); w.writerows(res["rows"])
        print(json.dumps({"out": str(OUT), "old_execution": {k: v["stats"] for k, v in results.items()}}, ensure_ascii=False), flush=True)
        return
    if a.old_routes:
        data = DayData(ds, need_dip=False)
        regime = RegimeTimeline()
        results = {
            "old_base": simulate(ds, data, include_new=False, dip_mode="none"),
            "old_label": simulate(ds, data, include_new=False, dip_mode="none", regime=regime, route=False),
            "old_weak": simulate(ds, data, include_new=False, dip_mode="none", regime=regime, route="weak"),
            "old_retreat": simulate(ds, data, include_new=False, dip_mode="none", regime=regime, route="retreat"),
            "old_climax": simulate(ds, data, include_new=False, dip_mode="none", regime=regime, route="climax"),
            "old_global": simulate(ds, data, include_new=False, dip_mode="none", regime=regime, route="global"),
            "old_full": simulate(ds, data, include_new=False, dip_mode="none", regime=regime, route="full"),
        }
        assert abs(results["old_base"]["stats"]["mult"] - 2.0943) < 0.0002, results["old_base"]["stats"]
        def sig_old(res):
            return [(r["buy_date"], r["code"], r["sig"], r["buy_px"], r["sell_px"]) for r in res["rows"]]
        assert sig_old(results["old_label"]) == sig_old(results["old_base"]), "旧主链regime标签改变成交"
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "old_routes_summary.json").write_text(json.dumps({k: v["stats"] for k, v in results.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
        for name, res in results.items():
            (OUT / f"{name}_decisions.json").write_text(json.dumps(res["decisions"], ensure_ascii=False, indent=1), encoding="utf-8")
            fields = sorted({k for r in res["rows"] for k in r if k != "later_candidates"})
            with (OUT / f"{name}_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
                w.writeheader(); w.writerows(res["rows"])
        print(json.dumps({"out": str(OUT), "old_routes": {k: v["stats"] for k, v in results.items()}}, ensure_ascii=False), flush=True)
        return
    original = json.loads((ROOT / "results/live/oversold_D_trades_20261203.json").read_text(encoding="utf-8"))["stats"]
    assert original["mult"] == 2.746 and original["n"] == 22, original
    data = DayData(ds)
    regime = RegimeTimeline()
    results = {
        "fixed_current": simulate(ds, data, include_new=True, dip_mode="fixed"),
        "continuous_current": simulate(ds, data, include_new=True, dip_mode="continuous"),
        "continuous_without_new": simulate(ds, data, include_new=False, dip_mode="continuous"),
        "continuous_without_dip": simulate(ds, data, include_new=True, dip_mode="none"),
        "fixed_without_new": simulate(ds, data, include_new=False, dip_mode="fixed"),
        "regime_label": simulate(ds, data, include_new=True, dip_mode="continuous", regime=regime, route=False),
        "regime_route": simulate(ds, data, include_new=True, dip_mode="continuous", regime=regime, route="full"),
        "regime_weak_only": simulate(ds, data, include_new=True, dip_mode="continuous", regime=regime, route="weak"),
        "regime_retreat_main_ban": simulate(ds, data, include_new=True, dip_mode="continuous", regime=regime, route="retreat"),
        "regime_dip_retreat_only": simulate(ds, data, include_new=True, dip_mode="continuous", regime=regime, route="dip"),
        "regime_climax0941": simulate(ds, data, include_new=True, dip_mode="continuous", regime=regime, route="climax"),
    }
    # 3A只打标签不得改变任何成交。
    def exec_signature(res):
        return [(r["buy_date"], r["code"], r["sig"], r["buy_px"], r["sell_px"]) for r in res["rows"]]
    assert exec_signature(results["regime_label"]) == exec_signature(results["continuous_current"]), "regime标签改变了基线成交"
    # 反例闸：已知 11/27 旧D无新规则时应有东山精密补位，禁止分钟线缺失吞掉。
    d27 = next(x for x in results["fixed_without_new"]["decisions"] if x["D"] == "2026-11-27")
    assert d27["chosen"] and d27["chosen"]["kind"] == "oversold" and d27["chosen"]["code"] == "002384", d27
    assert len(data.dip_cont_meta) == len(ds), (len(data.dip_cont_meta), len(ds))
    write_outputs(results, original, data)
    print(json.dumps({"out": str(OUT), "days": len(ds),
                      "original": original,
                      "variants": {k: v["stats"] for k, v in results.items()}}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
