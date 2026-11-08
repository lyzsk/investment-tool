# -*- coding: utf-8 -*-
"""mentor_samples_build.py — 高手情境样本库（11/2 架构：样本优先于抽象规则）。

把 tzzb 真人腿按 日×票×方向 聚成样本：五维 + 当时可见行情 + 结果(当日收/次日开收) + 原始腿。
只读业务库+行情库；样本写 results/mentor_samples/<ledger>.jsonl（幂等覆盖该 ledger 全量重建）。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/mentor/internal/samples_build.py --ledger liuyiqing [--days 2026-11-02,...]
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "ontology" / "knowledge"), str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"),
                str(ROOT / "scripts" / "services" / "liveline" / "runtime"), str(ROOT / "scripts" / "utils" / "lib")]
import dimensions as DM  # noqa: E402
import manual_backfill as MB  # noqa: E402
import world_snapshot as WS  # noqa: E402
from skill_aliases import ledger_id  # noqa: E402

OUT = ROOT / "results" / "mentor_samples"


def out_file(ledger):
    """样本随导师 skill 走(高内聚)：skills/<ledger>-skill/persona/samples.jsonl"""
    return ROOT / "skills" / f"{ledger}-skill" / "persona" / "samples.jsonl"


def legs(ledger, days=None):
    c = MB.db().cursor()
    sql = ("select date(record_time),stock_code,stock_name,side,record_time,price,qty from investment_tool.tzzb_record "
           "where record_type='bs_leg' and is_deleted=0 and ledger=%s")
    args = [ledger]
    if days:
        sql += " and date(record_time) in (" + ",".join(["%s"] * len(days)) + ")"
        args += days
    sql += " order by record_time"
    c.execute(sql, args)
    return c.fetchall()


def day_map(day):
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    out = {}
    if f.exists():
        for l in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(l)
                out[str(r.get("symbol") or "")[-6:]] = r
            except ValueError:
                pass
    return out


def next_day(day):
    ds = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if p.name > day and (p / "kline_day.jsonl").exists())
    return ds[0] if ds else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--days", default="")
    ap.add_argument("--out", default="", help="写到指定文件(自测/对照用，不覆盖正式 samples.jsonl)")
    ap.add_argument("--merge", action="store_true", help="配 --days：只重算这几天，其他日期保留原样(不整文件覆盖)")
    a = ap.parse_args()
    days = a.days.split(",") if a.days else None
    groups = defaultdict(list)
    names = {}
    for d, code, name, side, t, px, q in legs(ledger_id(a.ledger), days):
        if not code:
            continue
        names[str(code)] = name or names.get(str(code)) or ""
        groups[(str(d), str(code), "BUY" if "买" in str(side) else "SELL")].append((t.strftime("%H:%M:%S"), float(px or 0), float(q or 0)))
    samples = []
    for (day, code, side), ls in sorted(groups.items()):
        name = names.get(str(code)) or ""
        amount = sum(px * q for _, px, q in ls)
        qty = sum(q for _, _, q in ls)
        avg = round(amount / qty, 3) if qty else None
        first_t = ls[0][0] if ls else ""
        try:
            dims, feat = DM.build(day, code, at=first_t)
        except Exception as e:
            dims, feat = DM.unknown(), {"error": type(e).__name__}
        today = day_map(day).get(code) or {}
        nd = next_day(day)
        nxt = day_map(nd).get(code) if nd else None
        next_doc = {"date": nd, **{k: nxt.get(k) for k in ("open", "high", "low", "close")}} if nxt else {}
        # 11/7 P3：situation = first_t 当时可见；outcome 单独放，不跟情境混在一起。
        try:
            w = WS.snapshot(day, first_t, code, knowledge={}, persist=False, include_book=False)
            bv = ((w.get("now") or {}).get("book") or {}).get("value") or {}
            mi = (w.get("now") or {}).get("minute") or {}
            md = (((w.get("now") or {}).get("mood") or {}).get("value")) or {}
            ix = (((w.get("now") or {}).get("index") or {}).get("value")) or {}
            sg = (((w.get("now") or {}).get("signals") or {}).get("subject")) or []
            mc = (w.get("now") or {}).get("market_context") or {}
            th = (w.get("now") or {}).get("themes") or {}
            pc = today.get("preClose") or feat.get("pc")
            # 成交价优先用真人第一腿真实成交价（first_t 时点已知）；分钟只补形状/均价
            px = (ls[0][1] if ls else None) or bv.get("p") or mi.get("last_close")
            hi, lo = mi.get("high"), mi.get("low")
            vwap = mi.get("avg") or ((bv.get("a") / bv.get("v")) if bv.get("v") else None)
            # 质量分层：full=1m+3s/盘口+mood+panel/index；minute_panel=1m+panel 无 mood；minute_only=只有 1m；daily_only=只有日线
            has_intraday = bool(bv.get("p") or mi.get("last_close"))
            if has_intraday and mc.get("quality") == "live" and md:
                quality = "full"
            elif has_intraday and mc.get("quality") == "live":
                quality = "minute_panel"
            elif has_intraday:
                quality = "minute_only"
            elif today:
                quality = "daily_only"
            else:
                quality = "missing"
            stock_ctx = {"px": px, "vwap": vwap, "day_high_so_far": hi, "day_low_so_far": lo,
                         "pos": round((px - lo) / (hi - lo) * 100) if (px and hi and lo and hi > lo) else None,
                         "volume": sum(float(x.get("volume") or 0) for x in (mi.get("bars") or [])),
                         "minute_bars": mi.get("bars") or [], "last_bar": mi.get("last_bar"),
                         "book": {k: bv.get(k) for k in ("p", "a", "v", "b", "k")} if bv else {},
                         "quality": quality, "source": mi.get("source") or "book_snap"}
            situation = {
                "as_of": f"{day}T{first_t}", "px": px, "exec_px": avg, "first_leg_px": (ls[0][1] if ls else None),
                "pct": round((px / pc - 1) * 100, 2) if (px and pc) else None,
                "gap_pct": round((today.get("open") / pc - 1) * 100, 2) if (today.get("open") and pc) else None,
                "vwap": vwap, "day_high_so_far": hi, "day_low_so_far": lo,
                "pos": round((px - lo) / (hi - lo) * 100) if (px and hi and lo and hi > lo) else None,
                "mood": {k: md.get(k) for k in ("zt", "dt", "rise", "fall", "avg")},
                "index": {k: ix.get(k) for k in ("pct", "p", "t")},
                "market_context": mc,
                "themes": {"t": th.get("t"), "top_exact": (th.get("top_exact") or {}).get("theme"),
                           "top_concept": (th.get("top_concept") or {}).get("concept"),
                           "n_exact": th.get("n_exact"), "n_concepts": th.get("n_concepts"),
                           "ranked_exact": [{"rank": x.get("rank"), "theme": x.get("theme"), "n": x.get("n"),
                                             "max_board": x.get("max_board")} for x in (th.get("ranked_exact") or [])[:6]]},
                "stock_context": stock_ctx,
                "mentor_context": {"side": side, "avg_px": avg, "qty": qty, "n_legs": len(ls), "first_t": first_t, "legs": ls},
                "signals": [{"t": x.get("t"), "sig": x.get("sig"), "px": x.get("px")} for x in sg],
                "auction": ((w.get("now") or {}).get("auction") or {}).get("value"),
                "quality": quality,
                "provenance": {"book_t": ((w.get("now") or {}).get("book") or {}).get("t"),
                               "minute_bar": mi.get("last_bar"), "mood_t": (((w.get("now") or {}).get("mood") or {}).get("t")),
                               "index_t": (((w.get("now") or {}).get("index") or {}).get("t")),
                               "market_context_t": mc.get("t"), "market_context_source": mc.get("source")},
            }
        except Exception as e:   # noqa: BLE001
            situation = {"as_of": f"{day}T{first_t}", "quality": "error", "error": f"{type(e).__name__}: {e}"[:200]}
        # 老日期没有盘中数据 → 情境只能 daily_only，五维退回收盘版并明确标 close_fallback，不冒充 as-of
        dims_as_of = f"{day}T{first_t}"
        if situation.get("quality") in ("daily_only", "missing", "error") or dims.get("cycle_stage") == "无数据":
            try:
                dims_close, feat_close = DM.build(day, code)
                if dims_close and dims_close.get("cycle_stage") != "无数据":
                    dims, feat = dims_close, feat_close
                    dims_as_of = "close_fallback"
                elif dims.get("cycle_stage") == "无数据":
                    dims_as_of = "unavailable"
            except Exception:
                pass
        outcome = {"day": {k: today.get(k) for k in ("open", "high", "low", "close", "preClose")} if today else {},
                   "next": next_doc,
                   "available_at": f"{nd}T15:39:00" if nd else f"{day}T15:39:00"}
        # 买入腿: 次日到底有没有“高于成本+费用”的卖出机会；不能只看次日收盘
        if side == "BUY" and nxt and avg:
            try:
                o, h, l, c = (float(nxt[k]) for k in ("open", "high", "low", "close"))
                cost_buffer = 0.005
                next_doc.update({
                    "entry": avg,
                    "open_pct": round((o / avg - 1) * 100, 3),
                    "high_pct": round((h / avg - 1) * 100, 3),
                    "low_pct": round((l / avg - 1) * 100, 3),
                    "close_pct": round((c / avg - 1) * 100, 3),
                    "mfe_pct": round((h / avg - 1) * 100, 3),
                    "mae_pct": round((l / avg - 1) * 100, 3),
                    "profit": {
                        "cost_buffer": cost_buffer,
                        "open_ge_cost": o >= avg * (1 + cost_buffer),
                        "high_ge_cost": h >= avg * (1 + cost_buffer),
                        "close_ge_cost": c >= avg * (1 + cost_buffer),
                        "note": "high_ge_cost 是日线上界，实际能否成交还要分钟/3秒盘口",
                    },
                })
            except (KeyError, TypeError, ValueError):
                next_doc["profit"] = {"error": "next OHLC 不完整"}
        samples.append({"ledger": a.ledger, "date": day, "code": code, "side": side, "first_t": first_t,
                        "avg_px": avg, "qty": qty, "n_legs": len(ls), "legs": ls,
                        "dimensions": dims, "dimensions_as_of": dims_as_of,
                        "situation": situation, "outcome": outcome,
                        "next": next_doc})
    f = Path(a.out) if a.out else out_file(a.ledger)
    f.parent.mkdir(parents=True, exist_ok=True)
    new_count = len(samples)
    if a.merge and a.days and not a.out and f.exists():
        try:
            old = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
        except ValueError:
            old = []
        keep = [r for r in old if str(r.get("date")) not in set(days)]
        samples = keep + samples
        samples.sort(key=lambda r: (str(r.get("date")), str(r.get("code")), str(r.get("side"))))
        print(f"{a.ledger}: merge 保留 {len(keep)} + 重算 {len(samples) - len(keep)} = {len(samples)}")
    f.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in samples), encoding="utf-8")
    print(f"{a.ledger}: 样本 {len(samples)} 条 → {f}")
    assert new_count == len(groups)


if __name__ == "__main__":
    main()
