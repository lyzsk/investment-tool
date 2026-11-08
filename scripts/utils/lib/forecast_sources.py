# -*- coding: utf-8 -*-
"""expect与skill 06预测适配器：统一issued/available/target、独立核销和同期基准。"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "scripts" / "utils" / "lib"), str(ROOT / "scripts" / "paperline")]
import forecast_ledger as FL  # noqa: E402


def next_day(D):
    ds = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if p.name > D and (p / "kline_day.jsonl").exists())
    return ds[0] if ds else None


def bars(D):
    f = ROOT / "downloads" / "market" / D / "kline_day.jsonl"
    if not f.exists():
        return {}
    out = {}
    for l in f.open(encoding="utf-8"):
        r = json.loads(l)
        sym, code = r["symbol"], r["symbol"][-6:]
        expected = ("sh" if code.startswith(("6", "5", "11")) else "sz") + code
        if sym == expected:
            out[code] = r
    return out


def ingest_expect(c, D):
    f = ROOT / "results" / "_live" / D / "expect.json"
    if not f.exists():
        return 0
    doc = json.loads(f.read_text(encoding="utf-8"))
    issued = dt.datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")
    nd = next_day(D)
    actual = bars(nd) if nd else {}
    market_base = (sum(float(b["high"]) >= float(b["preClose"]) * 1.03 for b in actual.values()) / len(actual)) if actual else None
    n = 0
    for group in doc.get("明日聚焦") or []:
        theme = group.get("题材") or "未知"
        codes = []
        for text in group.get("梯队") or []:
            import re
            m = re.search(r"\((\d{6})\)", text)
            if m:
                codes.append(m.group(1))
        hits = []
        for code in codes:
            b = actual.get(code)
            hit = None if not b else float(b["high"]) >= float(b["preClose"]) * 1.03
            if hit is not None:
                hits.append(hit)
            dedupe = f"expect|{D}|{theme}|{code}"
            FL.put(c, source="expect", kind="candidate", code=code, issued_at=issued, available_at=issued,
                   target=f"{nd}|high_ge|3.0" if nd else None, horizon=1,
                   predicted="次日最高≥+3%", prob=None, context=f"题材:{theme}", dedupe=dedupe)
            if hit is not None:
                FL.settle(c, dedupe, "实际次日最高", hit, market_base)   # 同期全市场基准
            n += 1
    return n


def ingest_skill(c, D):
    import viewer
    import viewer_extra as X
    import replay_report as rr
    base = ROOT / "results" / "_live" / D
    if not base.exists():
        return 0
    lines = {x["id"]: x for x in (json.loads((ROOT / "scripts" / "paperline" / "lines.json").read_text(encoding="utf-8")).get("lines") or [])}
    import skill_names as SN
    for d in sorted(base.glob("live_*")):
        lines.setdefault(d.name, {"id": d.name, "name": SN.cn(d.name[5:]) + "skill", "mode": "watch", "kind": "mimic", "skill": d.name[5:], "live": True})
    records = []
    for lid, line in lines.items():
        bdir = base / lid
        if not bdir.exists():
            continue
        book = viewer.book(bdir, line)
        codes = {t["code"] for t in book["trades"]} | set(book["positions"]) | {o["code"] for v in book["versions"] for o in v["orders"] if o.get("code")}
        bars_ = viewer.charts(D, codes)
        tape = rr.load_tape(D)
        X.order_fates(bdir, book, tape, bars_)
        for v in book["versions"]:
            for o in v["orders"]:
                if o.get("code") not in codes:
                    continue
                fate = o.get("fate") or {}
                cat = fate.get("cat")
                if cat:
                    records.append((lid, v, o, cat))
    base_rate = sum(cat == "成交" for _, _, _, cat in records) / len(records) if records else None
    for lid, v, o, cat in records:
        dedupe = f"skill06|{D}|{lid}|{v['dir']}|{o.get('code')}|{o.get('id')}"
        issued = f"{D}T{v['trig']}"
        FL.put(c, source="skill06", kind="order_fill", code=o["code"], issued_at=issued, horizon=1,
               predicted=f"{o.get('side')} {o.get('op') or ''}{o.get('px')} 可成交", prob=None,
               context=f"skill:{lid}|{o.get('side')}", dedupe=dedupe)
        FL.settle(c, dedupe, cat, cat == "成交", base_rate)
    return len(records)


STANCE_UP = ("偏多", "看多", "做多", "多头", "买入", "加仓", "低吸", "进攻")
STANCE_DOWN = ("偏空", "看空", "做空", "空头", "防守", "回避", "卖出", "减仓", "偏减", "空仓")


def _hit_word(s, w):
    """关键词出现且不是被否定的（不追加仓位 / 不买入 不算）。"""
    import re
    for m in re.finditer(re.escape(w), s):
        if any(x in s[max(0, m.start() - 2):m.start()] for x in ("不", "未", "没", "勿", "别", "无")):
            continue
        return True
    return False


def _stance_dir(s):
    """咨询 06 的 stance 自由文本 → up/down；两边都出现 = 不判定，不硬猜。
    转债(11/12 开头)是 T+0，次日收盘方向口径不对，本适配器直接跳过，等专门的盘中适配器。"""
    s = str(s or "")
    # 先看明确方向词；避免“偏空防守…不把低吸认定…”这种同时出现低吸/防守的句子被判成两边都出现
    strong_dn = any(_hit_word(s, w) for w in ("偏空", "看空", "做空", "空头"))
    strong_up = any(_hit_word(s, w) for w in ("偏多", "看多", "做多", "多头"))
    if strong_dn != strong_up:
        return "down" if strong_dn else "up"
    up = any(_hit_word(s, w) for w in STANCE_UP)
    dn = any(_hit_word(s, w) for w in STANCE_DOWN)
    return ("up" if up else "down") if up != dn else None


def _consult_decision(d):
    """一个咨询目录的最终决策：优先 slow06（完整版终裁），再 slow/slow_partial，最后历史 fast。"""
    for name in ("slow06.json", "slow.json", "slow_partial.json", "fast.json"):
        f = d / name
        if not f.exists():
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        dec = doc.get("decision") or {}
        if dec:
            return f, dec
    return None, {}


def _market_base_up(actual):
    vals = [float(b["close"]) > float(b["preClose"]) for b in actual.values() if b.get("close") and b.get("preClose")]
    return (sum(vals) / len(vals)) if vals else None


def _cb_close(code, D):
    """转债 T+0: 当日 trends 最后一根 bar 的 p；没有返回 None。"""
    f = ROOT / "downloads" / "quotes" / "cb" / "trends" / f"{code}_{D}.json"
    try:
        j = json.loads(f.read_text(encoding="utf-8"))
        bars = j.get("bars") or []
        return float(bars[-1]["p"]) if bars and bars[-1].get("p") else None
    except (OSError, ValueError, KeyError):
        return None


def ingest_consult(c, D):
    """咨询 06 的方向判断进预测账本（11/6 TODO A）。
    口径：只记 06 明确偏多/偏空的票；T+1 收盘方向为核销目标，基线=次日全市场收涨占比。
    不记 fast 调试轮以外的内容；旧目录仍带 fast.json 的按同一口径补录，防重复用 dedupe。"""
    base_dir = ROOT / "results" / "_live" / D / "consult"
    if not base_dir.exists():
        return 0
    nd = next_day(D)
    actual = bars(nd) if nd else {}
    base = _market_base_up(actual)
    n = 0
    for d in sorted(p for p in base_dir.glob("*/*") if p.is_dir()):
        f, dec = _consult_decision(d)
        if not dec:
            continue
        pack = {}
        try:
            pack = json.loads((d / "pack.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        code = str(pack.get("code") or dec.get("code") or "")[-6:]
        if not (len(code) == 6 and code.isdigit()):
            continue
        stance = dec.get("stance")
        direction = _stance_dir(stance)
        if not direction:
            continue
        skill = str(pack.get("skill") or d.parent.name)
        issued = pack.get("at") or dt.datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")
        avail = dt.datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")
        # 转债 T+0：用决策时买一价(或现价) vs 当日最后一根趋势 bar；单独 kind，不混入次日收盘
        if code.startswith(("11", "12")):
            book = ((pack.get("live02") or {}).get("book") or {})
            ref = float(book.get("p") or 0) or (float((book.get("b") or [[0]])[0][0]) if book.get("b") else 0)
            close = _cb_close(code, D)
            if not ref or close is None:
                continue
            hit = (close < ref) if direction == "down" else (close > ref)
            FL.put(c, source="consult", kind="cb_stance", code=code, issued_at=issued, available_at=avail,
                   target=f"{D}|cb_close_from_at", horizon=0, predicted=str(stance)[:500], prob=None,
                   context=f"skill:{skill}|{direction}|cb_t0",
                   dedupe=f"consult|{D}|{skill}|{d.name}|cb")
            FL.settle(c, f"consult|{D}|{skill}|{d.name}|cb",
                      f"当日收盘 {close:g} vs 决策价 {ref:g} ({close / ref - 1:+.2%})", hit, None)
            n += 1
            continue
        dedupe = f"consult|{D}|{skill}|{d.name}"
        b = actual.get(code)
        hit, actual_txt = None, None
        if b and b.get("close") and b.get("preClose"):
            up = float(b["close"]) > float(b["preClose"])
            hit = up if direction == "up" else (not up)
            actual_txt = f"次日收盘 {b['close']} vs 昨收 {b['preClose']} ({float(b['close']) / float(b['preClose']) - 1:+.2%})"
        FL.put(c, source="consult", kind="stance", code=code, issued_at=issued, available_at=avail,
               target=f"{nd}|close_{direction}" if nd else None, horizon=1,
               predicted=str(stance)[:500], prob=None, context=f"skill:{skill}|{direction}", dedupe=dedupe)
        if hit is not None:
            FL.settle(c, dedupe, actual_txt, hit, base)
        n += 1
    return n


def main(D):
    c = FL.db()
    n = {"expect": ingest_expect(c, D), "skill06": ingest_skill(c, D), "consult": ingest_consult(c, D), "fage_spec": 0}
    c.commit()
    FL.write_summary(c)
    c.close()
    out = ROOT / "results" / "forecast" / "sources.json"
    old = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    old[D] = n
    out.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(n, ensure_ascii=False))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    arg = sys.argv[1] if len(sys.argv) > 1 else dt.date.today().isoformat()
    if arg in ("--backfill", "-b"):
        days = sorted(p.name for p in (ROOT / "results" / "_live").glob("20*") if (p / "consult").exists())
        for D in days:
            main(D)
    else:
        main(arg)
