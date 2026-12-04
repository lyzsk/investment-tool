# -*- coding: utf-8 -*-
"""zixuan_pool.py — 自选沉淀池 + 每日核销（2026-11-12 用户令：自选卡每天核销、沉淀、越做越好）

把「用户自选股快照 / 每晚自选卡候选 / 09:00 聚焦候选」按 code 合并去重，逐日累积；
每笔"推荐"（pick）记录推荐日收盘价，次日用 kline_day 自动核销：开盘缺口 / 收盘 / 最高 / 最低，
命中=收盘为正（stance=看多）或为负（stance=回避）；同时累计每只票、每个来源、每个题材的命中率。
参照项目现有方法：plan_review 的"买入腿→次日最高/收盘"口径、kline_score 的次日命中率、forecast_ledger 的按来源统计。

用法（零 token）：
  from zixuan_pool import record_picks, verify_pending, view, upsert
  record_picks("2026-11-12", [{"code":"603366","name":"日出东方","theme":"光伏","role":"龙头"}], source="zixuan_plan")
  verify_pending("2026-11-13")      # 用 11/13 的 kline 核销 11/12 的 picks
  lines = view("2026-11-13")
自测：python zixuan_pool.py
"""
import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
POOL = Path(__file__).resolve().parent / "zixuan_pool.json"
KLINE = ROOT / "downloads" / "market"


def _load_kline(day):
    out = {}
    f = KLINE / day / "kline_day.jsonl"
    if not f.exists():
        return out
    for line in f.open(encoding="utf-8", errors="replace"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        c = str(o.get("symbol") or "")[-6:]
        if c:
            out[c] = o
    return out


def load(path=POOL):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"_说明": "自选沉淀池：用户自选/自选卡/聚焦卡按 code 合并；items[code] 含 first_seen/last_seen/seen_days/sources/themes/role/first_close/last_close/ret/picks/stats", "updated": "", "items": {}}


def save(p, path=POOL):
    p["updated"] = dt.datetime.now().strftime("%Y-%m-%dT%H:%M")
    path.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")


def _item(p, code, name, day):
    it = p.setdefault("items", {}).setdefault(code, {
        "name": name, "first_seen": day, "last_seen": day, "days": [],
        "sources": [], "themes": [], "role": "", "first_close": None,
        "last_close": None, "last_date": "", "ret": None, "status": "active",
        "picks": [], "stats": {"picks": 0, "hits": 0, "hit_rate": None, "avg_close_ret": None},
    })
    if name and not it.get("name"):
        it["name"] = name
    it["first_seen"] = min(it.get("first_seen") or day, day)
    it["last_seen"] = max(it.get("last_seen") or day, day)
    days = it.setdefault("days", [])
    if day not in days:
        days.append(day)
        days.sort()
    it["seen_days"] = len(days)
    return it


def upsert(day, rows, source="", path=POOL):
    """只登记进池（自选/关注），不算推荐。rows: dict 或 (code,name)。同一天重复只计 1 天。"""
    p = load(path)
    kl = _load_kline(day)
    for r in rows or []:
        if isinstance(r, (list, tuple)):
            code, name, theme, role = r[0], (r[1] if len(r) > 1 else ""), "", ""
        else:
            code, name = r.get("code"), r.get("name") or ""
            theme, role = r.get("theme") or "", r.get("role") or ""
        code = str(code or "").strip()[-6:]
        if not code:
            continue
        it = _item(p, code, name, day)
        if source and source not in it.setdefault("sources", []):
            it["sources"].append(source)
        if theme and theme not in it.setdefault("themes", []):
            it["themes"].append(theme)
        if role:
            it["role"] = role
        o = kl.get(code)
        if o:
            it["first_close"] = it.get("first_close") or o.get("close")
            it["last_close"] = o.get("close")
            it["last_date"] = day
    save(p, path)
    return p


def record_picks(day, rows, source="zixuan_plan", stance="看多", path=POOL):
    """登记"推荐"并记推荐日收盘；同一天同来源同一票只记一次。"""
    p = load(path)
    kl = _load_kline(day)
    for r in rows or []:
        if isinstance(r, (list, tuple)):
            code, name, theme, role = r[0], (r[1] if len(r) > 1 else ""), "", ""
        else:
            code, name = r.get("code"), r.get("name") or ""
            theme, role = r.get("theme") or "", r.get("role") or ""
        code = str(code or "").strip()[-6:]
        if not code:
            continue
        it = _item(p, code, name, day)
        if source and source not in it.setdefault("sources", []):
            it["sources"].append(source)
        if theme and theme not in it.setdefault("themes", []):
            it["themes"].append(theme)
        if role:
            it["role"] = role
        ref = (kl.get(code) or {}).get("close")
        picks = it.setdefault("picks", [])
        if any(x.get("date") == day and x.get("source") == source for x in picks):
            continue
        picks.append({"date": day, "source": source, "stance": stance, "ref_close": ref, "verify": None})
    save(p, path)
    return p


def _next_kline_day(day, asof):
    base = KLINE
    ds = sorted(p.name for p in base.iterdir() if p.is_dir() and p.name[:2] == "20" and (p / "kline_day.jsonl").exists())
    nxt = [d for d in ds if day < d <= asof]
    return nxt[0] if nxt else None


def verify_pending(asof_day, path=POOL):
    """用 asof_day（含）之前的行情，核销所有未核销的 pick（只核销有下一交易日的）。"""
    p = load(path)
    changed = 0
    for code, it in (p.get("items") or {}).items():
        for pk in it.get("picks") or []:
            if pk.get("verify") is not None:
                continue
            nd = _next_kline_day(pk.get("date") or "", asof_day)
            if not nd:
                continue
            o = _load_kline(nd).get(code)
            ref = pk.get("ref_close")
            if not o or not ref:
                continue
            pc = o.get("preClose") or ref
            vr = {
                "next_day": nd,
                "open_gap": round((o["open"] / ref - 1) * 100, 2),
                "close_ret": round((o["close"] / ref - 1) * 100, 2),
                "high_ret": round((o["high"] / ref - 1) * 100, 2),
                "low_ret": round((o["low"] / ref - 1) * 100, 2),
                "hit": ((o["close"] / ref - 1) > 0) if pk.get("stance") != "回避" else ((o["close"] / ref - 1) < 0),
            }
            pk["verify"] = vr
            changed += 1
        picks = it.get("picks") or []
        vs = [x["verify"] for x in picks if x.get("verify")]
        st = it.setdefault("stats", {})
        st["picks"] = len(vs)
        st["hits"] = sum(1 for v in vs if v.get("hit"))
        st["hit_rate"] = round(100 * st["hits"] / st["picks"], 1) if st["picks"] else None
        st["avg_close_ret"] = round(sum(v.get("close_ret") or 0 for v in vs) / len(vs), 2) if vs else None
        fc, lc = it.get("first_close"), it.get("last_close")
        if fc and lc:
            it["ret"] = round((lc / fc - 1) * 100, 2)
    save(p, path)
    return p, changed


def _line(it, code):
    ret = it.get("ret")
    rs = f"{ret:+.2f}%" if ret is not None else "—"
    st = it.get("stats") or {}
    hr = f"命中{st['hit_rate']}%({st['picks']})" if st.get("picks") else "未核销"
    th = "/".join(it.get("themes") or []) or "—"
    return f"- {it.get('name') or ''}({code}) · {it.get('seen_days', 1)}天 · 首次 {it.get('first_seen')} · {rs} · {th} · {hr}"


def view(day, path=POOL, head=8):
    p = load(path)
    items = p.get("items") or {}
    if not items:
        return ["（空池）"]
    rows = [(c, it) for c, it in items.items()]
    new = sorted([x for x in rows if x[1].get("first_seen") == day], key=lambda x: -(x[1].get("ret") or -999))
    persist = sorted([x for x in rows if (x[1].get("seen_days") or 1) >= 3], key=lambda x: -(x[1].get("ret") or -999))
    strong = sorted([x for x in rows if (x[1].get("ret") or -999) >= 10], key=lambda x: -(x[1].get("ret") or -999))
    allp = [(c, it) for c, it in rows if (it.get("stats") or {}).get("picks")]
    hits = sum((it["stats"].get("hits") or 0) for _, it in allp)
    n = sum((it["stats"].get("picks") or 0) for _, it in allp)
    out = [f"（池内 {len(rows)} 只 · 更新 {p.get('updated','')}）"]
    if n:
        out.append(f"- 累计核销：{hits}/{n} 命中（{round(100*hits/n,1)}%）")
        from collections import defaultdict
        by_src, by_theme = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
        for c, it in rows:
            for pk in it.get("picks") or []:
                v = pk.get("verify")
                if not v:
                    continue
                ok = 1 if v.get("hit") else 0
                s = pk.get("source") or "?"
                by_src[s][0] += 1
                by_src[s][1] += ok
                for th in (it.get("themes") or ["?"]):
                    by_theme[th][0] += 1
                    by_theme[th][1] += ok
        if by_src:
            out.append("- 来源核销：" + " · ".join(f"{s} {h}/{nn}（{round(100*h/nn,1)}%）" for s, (nn, h) in sorted(by_src.items(), key=lambda kv: -kv[1][0])))
        if by_theme:
            top = sorted(by_theme.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))[:5]
            out.append("- 题材核销 top5：" + " · ".join(f"{t} {h}/{nn}" for t, (nn, h) in top))
    out.append("")
    out.append(f"**今日新增（{len(new)}）**")
    out += [_line(it, c) for c, it in new[:head]] or ["- 无"]
    out.append("")
    out.append(f"**持续跟踪（seen_days≥3，{len(persist)}）**")
    out += [_line(it, c) for c, it in persist[:head]] or ["- 无（样本还不够，先攒）"]
    out.append("")
    out.append(f"**近 5 日强势（ret≥+10%，{len(strong)}）**")
    out += [_line(it, c) for c, it in strong[:head]] or ["- 无"]
    cutoff = (dt.date.fromisoformat(day) - dt.timedelta(days=7)).isoformat()
    recent = []
    for c, it in rows:
        for pk in it.get("picks") or []:
            v = pk.get("verify")
            if v and (pk.get("date") or "") >= cutoff:
                recent.append((pk.get("date"), c, it, pk, v))
    recent.sort(key=lambda x: x[0], reverse=True)
    out.append("")
    out.append(f"**近 7 日核销（{len(recent)}）**")
    for d, c, it, pk, v in recent[:head]:
        out.append(f"- {d} {it.get('name') or ''}({c}) {pk.get('stance')} → 次日 开{v.get('open_gap'):+.2f}% 收{v.get('close_ret'):+.2f}% 高{v.get('high_ret'):+.2f}% 低{v.get('low_ret'):+.2f}% · {'命中' if v.get('hit') else '未中'}")
    if not recent:
        out.append("- 无（等下一交易日行情）")
    return out


if __name__ == "__main__":
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    KLINE = tmp
    for d, close, nxt_open, nxt_close in (("2026-11-12", 10.0, 10.5, 11.0), ("2026-11-13", 11.0, 11.2, 10.8)):
        (tmp / d).mkdir(parents=True)
        rec = {"symbol": "sz603366", "tradeDate": d, "open": close, "high": close, "low": close, "close": close, "preClose": close}
        (tmp / d / "kline_day.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
    pool = tmp / "pool.json"
    record_picks("2026-11-12", [{"code": "603366", "name": "日出东方", "theme": "光伏", "role": "龙头"}], "test", path=pool)
    p, changed = verify_pending("2026-11-13", pool)
    v = p["items"]["603366"]["picks"][0]["verify"]
    assert changed == 1 and v["close_ret"] == 10.0 and v["hit"] is True, v
    assert p["items"]["603366"]["stats"]["hit_rate"] == 100.0, p["items"]["603366"]["stats"]
    record_picks("2026-11-13", [{"code": "603366", "name": "日出东方"}], "test", path=pool)
    p = load(pool)
    assert len(p["items"]["603366"]["picks"]) == 2
    lines = view("2026-11-13", pool)
    assert any("日出东方" in x for x in lines), lines
    print("zixuan_pool selftest OK", len(lines), "lines")
