# -*- coding: utf-8 -*-
"""stock_character.py — 个股“股性”= 历史涨停/炸板行为（2026-11-03 用户校正；零 token）

不是“今天有没有触板”这种静态标签，而是：
- 近 N 日触板几次、封住几次、炸板几次；
- 最高连板几板、发生在哪天、当时是什么题材；
- 封板/炸板发生在几点（早盘/盘中/尾盘），炸板后有没有回封；
- 封住 vs 炸板后的次日开盘/收盘分布；
- 近 30 日振幅（振幅大 + 触板频繁 = 有低吸/套利土壤，不是必买）。
数据：MySQL investment_market.kline_day（日线）+ downloads/market/<D>/kline_minute.jsonl（分时，覆盖到的票才有）。
只用事件发生日及之前的数据，不偷看未来；次日收益仅用于历史统计，不用于当天决策。
"""
import datetime as dt
import gzip
import json
import re
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MKT = ROOT / "downloads" / "market"
_DB = {}
_MCACHE = {}


def _sym(code):
    return ("sh" if str(code).startswith(("6", "11", "5")) else "sz") + str(code)


def _db():
    if "c" not in _DB:
        try:
            import sys
            sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
            import plan_review as PR
            _DB["c"] = PR.db()
        except Exception:   # noqa: BLE001
            _DB["c"] = None
    return _DB["c"]


def bars(code, day, n=260):
    c = _db()
    if not c:
        return []
    try:
        cur = c.cursor()
        cur.execute(
            "select trade_date, open, high, low, close, pre_close, limit_up, amount from investment_market.kline_day "
            "where symbol=%s and trade_date<=%s order by trade_date desc limit %s", (_sym(code), day, n))
        rows = cur.fetchall()
    except Exception:   # noqa: BLE001
        return []
    out = []
    for r in rows:
        if r[4] is None:
            continue
        out.append({"d": str(r[0]), "open": float(r[1] or 0), "high": float(r[2] or 0), "low": float(r[3] or 0),
                    "close": float(r[4]), "pre": float(r[5] or 0), "up": float(r[6]) if r[6] else None,
                    "amount": float(r[7] or 0)})
    return list(reversed(out))


def _limit(r):
    return bool(r.get("up")) and abs(r["close"] - r["up"]) < 0.005


def _touch(r):
    return bool(r.get("up")) and r.get("high", 0) >= r["up"] - 1e-6


def _minute(day, code):
    p = MKT / day / "kline_minute.jsonl"
    if not p.exists():
        return None
    key = (day, code)
    if key in _MCACHE:
        return _MCACHE[key]
    rs = []
    try:
        for l in p.open(encoding="utf-8"):
            try:
                j = json.loads(l)
            except ValueError:
                continue
            if j.get("symbol") == _sym(code):
                rs.append(j)
    except OSError:
        return None
    rs.sort(key=lambda x: x.get("barTime") or "")
    _MCACHE[key] = rs or None
    return _MCACHE[key]


_BOOKC = {}


def _book_at(day, code, hhmm, up, at_limit=True):
    """3 秒盘口：取 hhmm 之后 2 分钟内的第一条；at_limit=True 只认买一价=涨停（封单），
    False 取炸板后第一条（看买一剩多少）。"""
    key = (day, code)
    if key not in _BOOKC:
        p = MKT / day / "book_snap.jsonl.gz"
        if not p.exists():
            p = MKT / day / "book_snap.jsonl"
        rows = []
        if p.exists():
            op = gzip.open if p.suffix == ".gz" else open
            try:
                with op(p, "rt", encoding="utf-8") as fh:
                    for line in fh:
                        try:
                            j = json.loads(line)
                        except ValueError:
                            continue
                        if j.get("s") == _sym(code) and j.get("t"):
                            rows.append(j)
            except OSError:
                rows = []
        _BOOKC[key] = rows
    if not hhmm:
        return None
    try:
        base = dt.datetime.strptime(hhmm[:5], "%H:%M")
        end = base + dt.timedelta(minutes=2)
    except ValueError:
        return None
    for j in _BOOKC[key]:
        t = str(j.get("t") or "")[:8]
        try:
            tt = dt.datetime.strptime(t, "%H:%M:%S")
        except ValueError:
            continue
        if not (base <= tt <= end):
            continue
        b = j.get("b") or []
        if not b:
            continue
        px, qty = b[0][0], b[0][1]
        if at_limit and (not up or not px or abs(px - up) >= 1e-6):
            continue
        return {"px": px, "bid1": qty, "bid5": sum(x[1] for x in b), "t": t}
    return None


def _seal_state(rs, up):
    """返回 (是否收盘封住, 首封, 末封, 开板次数, 炸板时刻)；无分时返回 None。"""
    if not rs:
        return None
    sealed = [r for r in rs if abs(r["close"] - up) < 1e-6]
    if not sealed:
        touched = [r for r in rs if r["high"] >= up - 1e-6]
        t = touched[0]["barTime"][11:16] if touched else None
        return (False, t, None, 0, t)
    first = sealed[0]["barTime"][11:16]
    last = sealed[-1]["barTime"][11:16]
    opens, prev = 0, False
    for r in rs:
        s = abs(r["close"] - up) < 1e-6
        if prev and not s:
            opens += 1
        prev = s
    close_sealed = abs(rs[-1]["close"] - up) < 1e-6
    break_t = None
    if not close_sealed:
        after = False
        for r in rs:
            if r["barTime"][11:16] == last:
                after = True
                continue
            if after and abs(r["close"] - up) > 1e-6:
                break_t = r["barTime"][11:16]
                break
    return (close_sealed, first, last, opens, break_t)


def _theme(day, code):
    """轻量：从当天 md 的 `### 题材` 表里反查该票挂的题材（只读当天文件）。"""
    try:
        for f in sorted((ROOT / "md").glob(f"*/{day}.md")):
            text = f.read_text(encoding="utf-8", errors="replace")
            theme = None
            for line in text.splitlines():
                if line.startswith("### "):
                    theme = line[4:].strip()
                elif theme and line.startswith("|") and re.search(rf"(?<!\d){re.escape(str(code))}(?!\d)", line):
                    if theme not in ("涨停分析", "复盘持仓", "龙虎榜", "竞价", "收评", "午评"):
                        return theme
    except OSError:
        pass
    return ""


def events(code, day, look=120):
    bs = bars(code, day, look + 40)
    if not bs:
        return []
    out = []
    for i, r in enumerate(bs):
        if i < len(bs) - look or not _touch(r):
            continue
        h = 0
        j = i
        while j >= 0 and _limit(bs[j]):
            h += 1
            j -= 1
        up = r.get("up")
        ms = _seal_state(_minute(r["d"], code), up) if up else None
        close_sealed = _limit(r)
        first = last = brk = None
        opens = 0
        if ms:
            close_sealed, first, last, opens, brk = ms
        kind = "封住" if close_sealed else ("炸板" if last else "触板未封")
        if close_sealed:
            board_attempt = h
        else:   # 炸板/触板未封：算“ attempted board”，前面如果已封过就 +1
            prev_streak, j = 0, i - 1
            while j >= 0 and _limit(bs[j]):
                prev_streak += 1
                j -= 1
            board_attempt = prev_streak + 1
        nxt = bs[i + 1] if i + 1 < len(bs) else None
        sb = _book_at(r["d"], code, first, up) if up else None
        bb = _book_at(r["d"], code, brk, up, at_limit=False) if up and brk else None
        seal_amt = round(sb["px"] * sb["bid1"] / 1e8, 2) if sb and sb.get("bid1") else None
        seal_ratio = round(seal_amt / (r["amount"] / 1e8), 3) if seal_amt and r.get("amount") else None
        break_amt = round(bb["px"] * bb["bid1"] / 1e8, 2) if bb and bb.get("bid1") else None
        drop = round(1 - (break_amt / seal_amt), 3) if break_amt is not None and seal_amt else None
        def pct(x):
            return round((x / r["close"] - 1) * 100, 2) if x and r["close"] else None
        out.append({
            "d": r["d"], "kind": kind, "board": board_attempt, "sealed": close_sealed,
            "first": first, "last": last, "opens": opens, "break": brk,
            "seal_amt": seal_amt, "seal_ratio": seal_ratio, "break_amt": break_amt, "seal_drop": drop,
            "tail": bool(brk and brk >= "14:00"), "pct": round((r["close"] / r["pre"] - 1) * 100, 2) if r.get("pre") else None,
            "amp": round((r["high"] - r["low"]) / r["pre"] * 100, 2) if r.get("pre") else None,
            "theme": _theme(r["d"], code),
            "next_open": pct(nxt["open"]) if nxt else None, "next_close": pct(nxt["close"]) if nxt else None,
            "next_high": pct(nxt["high"]) if nxt else None,
        })
    return out


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 2) if xs else None


def _rng(xs):
    xs = [x for x in xs if x is not None]
    return (round(min(xs), 2), round(max(xs), 2)) if xs else (None, None)


def profile(code, day, look=120):
    ev = events(code, day, look)
    bs = bars(code, day, 40)
    amp30 = _med([round((r["high"] - r["low"]) / r["pre"] * 100, 2) for r in bs[-30:] if r.get("pre")]) if bs else None
    sealed = [e for e in ev if e["kind"] == "封住"]
    broken = [e for e in ev if e["kind"] != "封住"]
    maxb = max(ev, key=lambda e: e["board"]) if ev else None
    max_sealed = max((e for e in ev if e["kind"] == "封住"), key=lambda e: e["board"], default=None)
    rate = len(sealed) / len(ev) if ev else None
    lines = []
    if ev:
        lines.append(f"近{look}日触板{len(ev)}次: 封住{len(sealed)}/炸板{len(broken)}" + (f"(封板率{rate:.0%})" if rate is not None else ""))
        if max_sealed:
            lines.append(f"最高封住{max_sealed['board']}板({max_sealed['d']}" + (f", {max_sealed['theme']}" if max_sealed.get("theme") else "") + ")")
        if maxb and (not max_sealed or maxb["board"] > max_sealed["board"]):
            lines.append(f"最高触板{maxb['board']}板({maxb['d']}, 未封)" + (f", {maxb['theme']}" if maxb.get("theme") else ""))
        withbook = [e for e in ev if e.get("seal_amt") is not None]
        if withbook:
            e = withbook[-1]
            s = f"封单: {e['d'][5:]} {e.get('first') or '?'} {e['seal_amt']:.2f}亿"
            if e.get("seal_ratio") is not None:
                s += f"/成交{e['seal_ratio']:.0%}"
            if e.get("break_amt") is not None:
                s += f" → 炸板买一{e['break_amt']:.2f}亿"
                if e.get("seal_drop") is not None:
                    s += f"(-{e['seal_drop']:.0%})"
            lines.append(s)
        if sealed:
            bits = []
            for e in sealed[-4:]:
                th = f",{e['theme']}" if e.get("theme") else ""
                bits.append(f"{e['d'][5:]}({e['board']}板{th})")
            lines.append("封住样本: " + " / ".join(bits))
        br = [e for e in ev if e["kind"] != "封住"]
        if br:
            bits = []
            for e in br[-5:]:
                t = e.get("break") or e.get("first") or "?"
                th = f",{e['theme']}" if e.get("theme") else ""
                bits.append(f"{e['d'][5:]} {t} {e['board']}板{e['kind']}{th}{'(尾盘)' if e.get('tail') else ''}")
            lines.append("炸板/未封: " + " / ".join(bits))
        for label, group in (("封住", sealed), ("炸板", broken)):
            if not group:
                continue
            nx = [e for e in group if e.get("next_close") is not None]
            if not nx:
                lines.append(f"{label}后次日: 本次样本还没有次日")
                continue
            lo, hi = _rng([e["next_close"] for e in nx])
            lines.append(f"{label}后次日: 开{_med([e['next_open'] for e in nx])}%/收{_med([e['next_close'] for e in nx])}%(收区间{lo}~{hi}, n={len(nx)})")
    if amp30 is not None:
        lines.append(f"近30日振幅中位{amp30:.1f}%")
    return {"code": code, "events": ev, "sealed": len(sealed), "broken": len(broken),
            "max_board": maxb["board"] if maxb else None, "text": "；".join(lines) if lines else "近120日无触板样本"}


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for c in sys.argv[1:]:
        p = profile(c, "2026-11-03")
        print(c, p["text"])
        for e in p["events"][-8:]:
            print(" ", e)
