# -*- coding: utf-8 -*-
"""thread_watch.py — 决策线程失效/到点盯盘（P1，零 token；2026-11-07 用户批）

做什么：读当天 thread（含从 decision ledger 回填的旧决策），按 invalid_if_rules（模型给的机械版）
或 invalid_if 人话回退解析，逐条用同一个 WorldSnapshot(as_of) 判断；命中就：
  ① 写 results/_live/<day>/threads/events.jsonl
  ② 推微信“上一版计划失效/到点”，带现价、均价、日高、触发条件
  ③ 不自动交易；不花 token。P2 的“失效后重跑 chain”由事件队列另行接。

用法：
  python thread_watch.py --once --date 2026-11-06 --at 09:43:24 [--dry] [--reset]
  python thread_watch.py --run --date 2026-11-06 [--dry]
  python thread_watch.py --rules --date 2026-11-06        # 只打印解析出的机械条件，不评估
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = ROOT / "results" / "_live"
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "scripts" / "utils" / "hermes"),
                str(ROOT / "scripts" / "utils" / "lib")]
import world_snapshot as WS  # noqa: E402
import threads as TH  # noqa: E402

PRICE_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)")


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _near(entry, value):
    """人话回退解析：只保留离上一版价格 ±20% 的阈值，避免把 600838/603955 的价格套到 002708。"""
    p = _num(entry.get("price"))
    if p and value and not (p * 0.8 <= value <= p * 1.2):
        return False
    return True


def parse_rules(entry):
    """优先 invalid_if_rules；没有就解析 invalid_if/next_check 人话。返回 (rules, notes)。"""
    structured = entry.get("invalid_if_rules") or []
    rules, notes = [], []
    for r in structured:
        if isinstance(r, dict) and r.get("kind"):
            rules.append({**r, "source": "structured"})
    if rules:
        return rules, notes
    text = " ".join(str(entry.get(k) or "") for k in ("invalid_if", "next_check", "action"))
    if not text.strip():
        return [], ["empty"]
    # 均价线跌破
    if "均价" in text and re.search(r"(跌破|失守|下破|破)", text):
        rules.append({"kind": "vwap_break", "source": "text", "note": "人话: 跌破均价线"})
    # 价格下破 / 上破
    for m in re.finditer(r"(?:跌破|失守|下破|低于|下方)\s*([0-9]+(?:\.[0-9]+)?)", text):
        v = _num(m.group(1))
        if v and _near(entry, v):
            rules.append({"kind": "price_below", "value": v, "source": "text", "note": m.group(0)[:40]})
            break
    for m in re.finditer(r"(?:站上|收复|上破|突破|高于|上方)\s*([0-9]+(?:\.[0-9]+)?)", text):
        v = _num(m.group(1))
        if v and _near(entry, v):
            rules.append({"kind": "price_above", "value": v, "source": "text", "note": m.group(0)[:40]})
            break
    # 从高点回落 %
    for m in re.finditer(r"(?:回落|回撤)\s*(?:≥|超过|超)?\s*([0-9]+(?:\.[0-9]+)?)\s*%", text):
        v = _num(m.group(1))
        if v:
            rules.append({"kind": "pct_from_high", "value": v, "source": "text", "note": m.group(0)[:40]})
            break
    # 时间点：next_check 里的 HH:MM
    for m in re.finditer(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", str(entry.get("next_check") or "")):
        hm = f"{int(m.group(1)):02d}:{m.group(2)}"
        if "09:15" <= hm <= "15:05":
            rules.append({"kind": "time", "value": hm, "source": "text", "note": "next_check 到点"})
    # 市场涨停家数
    for m in re.finditer(r"涨停家数[^0-9]{0,12}(低于|少于|回升至|高于|超过)\s*([0-9]+)", text):
        v = _num(m.group(2))
        if v is not None:
            kind = "market_zt_below" if m.group(1) in ("低于", "少于") else "market_zt_above"
            rules.append({"kind": kind, "value": v, "source": "text", "note": m.group(0)[:50]})
    # 去重
    seen, out = set(), []
    for r in rules:
        key = (r["kind"], r.get("value"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    if not out:
        notes.append("unparsed")
    return out, notes


def _world(day, at, code, cache):
    key = (day, at, code)
    if key not in cache:
        cache[key] = WS.snapshot(day, at, code, persist=False)
    return cache[key]


def _pct(a, b):
    return round((a / b - 1) * 100, 2) if a and b else None


def evaluate(rule, entry, day, at, cache):
    w = _world(day, at, entry.get("code"), cache)
    book = (w.get("now") or {}).get("book") or {}
    val = book.get("value") or {}
    p = _num(val.get("p"))
    age = book.get("age_s")
    minute = (w.get("now") or {}).get("minute") or {}
    mood = (((w.get("now") or {}).get("mood") or {}).get("value") or {})
    kind = rule.get("kind")
    v = _num(rule.get("value"))
    if kind in ("price_below", "price_above", "pct_from_high", "pct_from_decision", "vwap_break") and not p:
        return {"hit": False, "state": "no_price"}
    if age is not None and age > 30:
        return {"hit": False, "state": "stale_book", "age_s": age}
    if kind == "price_below":
        hit = p <= v if v else False
        return {"hit": bool(hit), "rule": rule, "现价": p, "阈值": v}
    if kind == "price_above":
        hit = p >= v if v else False
        return {"hit": bool(hit), "rule": rule, "现价": p, "阈值": v}
    if kind == "vwap_break":
        vwap = _num(minute.get("avg"))
        if vwap is None:
            a, vol = _num(val.get("a")), _num(val.get("v"))
            vwap = (a / vol) if a and vol else None
        hit = bool(vwap and p < vwap)
        return {"hit": hit, "rule": rule, "现价": p, "均价": round(vwap, 4) if vwap else None}
    if kind == "pct_from_high":
        hi = _num(minute.get("high")) or _num(entry.get("day_high_ref"))
        hit = bool(hi and v is not None and (p / hi - 1) * 100 <= -v)
        return {"hit": hit, "rule": rule, "现价": p, "日高": hi, "回落%": _pct(p, hi)}
    if kind == "pct_from_decision":
        base = _num(entry.get("price"))
        hit = bool(base and v is not None and abs((p / base - 1) * 100) >= v)
        return {"hit": hit, "rule": rule, "现价": p, "上一版价": base, "变动%": _pct(p, base)}
    if kind == "signal":
        since = str(entry.get("world_at") or "")[11:19]
        rows = [r for r in WS.signal_rows(day, at, entry.get("code")) if str(r.get("t") or "") > since]
        hit = any(str(r.get("sig")) == str(rule.get("value")) for r in rows)
        return {"hit": hit, "rule": rule, "新信号": [{"t": r.get("t"), "sig": r.get("sig"), "px": r.get("px")} for r in rows[-5:]]}
    if kind == "time":
        # 只认“到点后 15 分钟内”，避免回放/晚启动把 09:25 的 next_check 在 09:43 全部补推
        now_h, tm_h = _sec(at), _sec(str(rule.get("value") or "") + ":00")
        hit = now_h is not None and tm_h is not None and 0 <= now_h - tm_h <= 15 * 60
        return {"hit": hit, "rule": rule, "到点": rule.get("value"), "late_s": (now_h - tm_h) if (now_h and tm_h) else None}
    if kind == "market_zt_below":
        zt = _num(mood.get("zt"))
        return {"hit": bool(zt is not None and v is not None and zt < v), "rule": rule, "zt": zt, "阈值": v}
    if kind == "market_zt_above":
        zt = _num(mood.get("zt"))
        return {"hit": bool(zt is not None and v is not None and zt >= v), "rule": rule, "zt": zt, "阈值": v}
    return {"hit": False, "state": "unknown_kind", "rule": rule}


def _state_file(day):
    return LIVE / day / "threads" / "watch_state.json"


def load_state(day):
    try:
        return json.loads(_state_file(day).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(day, st):
    p = _state_file(day)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def _key(entry, ev):
    r = ev.get("rule") or {}
    raw = f"{entry.get('decision_id')}|{r.get('kind')}|{r.get('value')}|{r.get('note') or ''}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _trigger_line(ev):
    r = ev.get("rule") or {}
    kind = r.get("kind")
    if kind == "vwap_break":
        return f"触发：跌破均价线；现价 {ev.get('现价')} < 均价 {ev.get('均价')}"
    if kind == "price_below":
        return f"触发：现价 {ev.get('现价')} ≤ {ev.get('阈值')}（{r.get('note') or 'price_below'}）"
    if kind == "price_above":
        return f"触发：现价 {ev.get('现价')} ≥ {ev.get('阈值')}（{r.get('note') or 'price_above'}）"
    if kind == "pct_from_high":
        return f"触发：从日高 {ev.get('日高')} 回落 {ev.get('回落%')}%（阈值 -{r.get('value')}%）"
    if kind == "pct_from_decision":
        return f"触发：较上一版价 {ev.get('上一版价')} 变动 {ev.get('变动%')}%"
    if kind == "signal":
        return f"触发：出现 {r.get('value')} 信号 {ev.get('新信号')}"
    if kind == "time":
        return f"触发：到点 {r.get('value')}（next_check）"
    if str(kind).startswith("market_zt"):
        return f"触发：涨停家数 {ev.get('zt')}（阈值 {ev.get('阈值')}）"
    return f"触发：{kind}"


def _text_multi(entry, hits, at, day):
    lines = [f"【计划失效/到点】{day} {at}", f"{entry.get('skill')} {entry.get('name') or ''}({entry.get('code')})",
             f"上一版 {str(entry.get('world_at') or '')[11:16]}：{entry.get('stance') or ''}"]
    lines += [_trigger_line(ev) for ev in hits]
    lines.append(f"人话失效条件：{entry.get('invalid_if') or ''}")
    lines.append("只提醒，不自动交易；要重判回我一句。")
    return "\n".join(lines)


def _text(entry, ev, at, day):
    return _text_multi(entry, [ev], at, day)


def run_once(day, at=None, dry=False, reset=False, verbose=True, code=None):
    at = str(at or dt.datetime.now().strftime("%H:%M:%S"))[:8]
    if reset:
        save_state(day, {})
    st = load_state(day)
    all_threads = [e for e in TH.load_all(day) if str(e.get("status") or "ok") == "ok"
                   and (not code or str(e.get("code")) == str(code))]
    cache = {}
    events = []
    for e in all_threads:
        w = str(e.get("world_at") or "")
        if w[:10] != day or w[11:19] >= at:
            continue
        rules, notes = parse_rules(e)
        if notes and "unparsed" in notes:
            k = f"unparsed|{e.get('decision_id')}"
            if k not in st:
                st[k] = {"at": f"{day}T{at}", "kind": "unparsed"}
                _append_event(day, {"at": at, "thread_id": e.get("thread_id"), "decision_id": e.get("decision_id"),
                                    "kind": "unparsed", "entry": e.get("invalid_if")})
            continue
        hits = []
        for r in rules:
            ev = evaluate(r, e, day, at, cache)
            if not ev.get("hit"):
                continue
            k = _key(e, ev)
            last = st.get(k)
            if last and last.get("at", "")[-8:] and abs(_sec(at) - _sec(last["at"][-8:])) < 1800:
                continue
            ev.update({"at": at, "thread_id": e.get("thread_id"), "decision_id": e.get("decision_id"),
                       "kind": r.get("kind"), "entry": {k2: e.get(k2) for k2 in
                       ("skill", "code", "name", "world_at", "stance", "action", "invalid_if", "next_check", "price")}})
            st[k] = {"at": f"{day}T{at}", "kind": r.get("kind"), "value": r.get("value")}
            events.append(ev)
            _append_event(day, ev)
            hits.append(ev)
        if hits:
            text = _text_multi(e, hits, at, day)
            if verbose:
                print(("DRY " if dry else "PUSH ") + text.replace("\n", " | "))
            if not dry:
                try:
                    import wx_send
                    wx_send.send(text, src="thread_watch", raw=True, wait=60)
                except Exception as ex:   # noqa: BLE001
                    _append_event(day, {"at": at, "thread_id": e.get("thread_id"), "kind": "push_error", "error": repr(ex)[:200]})
                # 11/7 P2：只有“失效类”命中才自动重判；time=next_check 到点只提醒，不消耗 1 次/票/日
                if any(str(h.get("kind")) != "time" for h in hits):
                    try:
                        import recall
                        q = recall.enqueue(day, e, hits, at)
                        _append_event(day, {"at": at, "thread_id": e.get("thread_id"), "kind": "recall_enqueue", **q})
                    except Exception as ex:   # noqa: BLE001
                        _append_event(day, {"at": at, "thread_id": e.get("thread_id"), "kind": "recall_error", "error": repr(ex)[:200]})
    save_state(day, st)
    return {"day": day, "at": at, "threads": len(all_threads), "events": len(events),
            "kinds": sorted({e.get("kind") for e in events}), "dry": dry}


def _sec(t):
    try:
        h, m, s = (int(x) for x in str(t)[:8].split(":"))
        return h * 3600 + m * 60 + s
    except (TypeError, ValueError):
        return 0


def _append_event(day, ev):
    p = LIVE / day / "threads" / "events.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--at", default=dt.datetime.now().strftime("%H:%M:%S"))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--rules", action="store_true")
    ap.add_argument("--code", default="")
    a = ap.parse_args()
    if a.rules:
        for e in TH.load_all(a.date):
            if a.code and str(e.get("code")) != a.code:
                continue
            rules, notes = parse_rules(e)
            print(json.dumps({"decision_id": e.get("decision_id"), "code": e.get("code"), "world_at": e.get("world_at"),
                              "rules": rules, "notes": notes}, ensure_ascii=False))
        return
    if a.run:
        while dt.datetime.now().strftime("%H:%M") <= "15:05":
            try:
                r = run_once(a.date, dt.datetime.now().strftime("%H:%M:%S"), a.dry, code=a.code)
                if r["events"]:
                    print(json.dumps(r, ensure_ascii=False))
            except Exception as ex:   # noqa: BLE001
                print(f"[thread_watch] {type(ex).__name__}: {ex}", file=sys.stderr)
            time.sleep(20)
        return
    print(json.dumps(run_once(a.date, a.at, a.dry, a.reset, code=a.code), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
