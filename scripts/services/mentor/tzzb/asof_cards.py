# -*- coding: utf-8 -*-
"""asof_cards.py — 把 samples.jsonl 的 as-of 情境卡抽成重蒸馏素材（零 token）

用法：
  scripts/.venv/Scripts/python.exe -X utf8 scripts/services/mentor/tzzb/asof_cards.py \
    --date 2026-11-06 --ledgers zhiyingjuexin,liuyiqing,buchitudou0 \
    --out results/redistill/asof_cards/2026-11-06

输出 cards.json + cards.md。situation 与 outcome 严格分开：outcome 只给核销用，不得当情境引用。
quality: full > minute_panel > minute_only > daily_only；none/缺失不生成。
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_LEDGERS = "zhiyingjuexin,liuyiqing,buchitudou0"
LEVEL = {"full": 4, "minute_panel": 3, "minute_only": 2, "daily_only": 1}


def samples_file(ledger):
    return ROOT / "skills" / f"{ledger}-skill" / "persona" / "samples.jsonl"


def name_map():
    """旧样本的 name 可能为空；用最新 security_master 补，不猜。"""
    for d in sorted((ROOT / "downloads" / "market").glob("20*"), reverse=True):
        f = d / "security_master.jsonl"
        if not f.exists():
            continue
        out = {}
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("code") and r.get("name"):
                out[str(r["code"])] = str(r["name"])
        if out:
            return out
    return {}


def _mc(mc):
    if not isinstance(mc, dict):
        return None
    out = {k: mc.get(k) for k in ("t", "source", "age_s", "stale") if mc.get(k) is not None}
    a = mc.get("a_share") or {}
    out["a_share"] = {k: {kk: v.get(kk) for kk in ("name", "t", "p", "pct", "d30_pct", "source") if v.get(kk) is not None}
                      for k, v in a.items() if isinstance(v, dict)}
    for k in ("asia", "global"):
        if isinstance(mc.get(k), dict):
            out[k] = mc[k]
    return out


def compact(r):
    s = r.get("situation") or {}
    if not isinstance(s, dict) or not s:
        return None
    keep = ("as_of", "px", "exec_px", "first_leg_px", "pct", "gap_pct", "vwap",
            "day_high_so_far", "day_low_so_far", "pos", "mood", "index", "themes",
            "signals", "auction", "quality", "provenance")
    out = {k: s.get(k) for k in keep if s.get(k) is not None}
    out["market_context"] = _mc(s.get("market_context"))
    sc = s.get("stock_context") or {}
    if isinstance(sc, dict):
        out["stock_context"] = {k: sc.get(k) for k in ("px", "vwap", "day_high_so_far", "day_low_so_far", "pos",
                                                       "volume", "last_bar", "book", "quality", "source")
                                if sc.get(k) is not None}
    return out


def build(day, ledgers):
    buckets = {}
    nm = name_map()
    for ledger in ledgers:
        f = samples_file(ledger)
        b = buckets.setdefault(ledger, {"missing": False, "cards": [], "daily_only": []})
        if not f.exists():
            b["missing"] = True
            continue
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get("date")) != day:
                continue
            s = r.get("situation") or {}
            q = s.get("quality") if isinstance(s, dict) else None
            if not q or q == "none":
                continue
            item = {
                "ledger": ledger,
                "date": day,
                "code": r.get("code"),
                "name": r.get("name") or nm.get(str(r.get("code")), ""),
                "side": r.get("side"),
                "first_t": r.get("first_t"),
                "kind": r.get("kind") or "trade",
                "quality": q,
                "situation": compact(r),
                "outcome": r.get("outcome"),
                "mentor_context": s.get("mentor_context") if isinstance(s, dict) else None,
                "dimensions": r.get("dimensions"),
            }
            (b["cards"] if q in ("full", "minute_panel", "minute_only") else b["daily_only"]).append(item)
    for v in buckets.values():
        v["cards"].sort(key=lambda x: (x.get("first_t") or "", str(x.get("code"))))
    return buckets


def to_md(day, buckets):
    L = [f"# {day} as-of 情境卡（重蒸馏素材；outcome 只给核销，不得当情境引用）", ""]
    for ledger, b in buckets.items():
        L.append(f"## {ledger}")
        if b.get("missing"):
            L.append("- samples.jsonl 缺失")
            L.append("")
            continue
        cards = b.get("cards") or []
        L.append(f"- 盘中/分钟卡 {len(cards)} 张；daily_only {len(b.get('daily_only') or [])} 张")
        if not cards:
            L.append("- 当日无 full/minute_panel/minute_only 卡（不得用日线样本冒充盘中情境）")
        for c in cards:
            L.append("")
            L.append(f"### {c.get('code')} {c.get('name')} {c.get('side')} first_t={c.get('first_t')} quality={c.get('quality')}")
            L.append("```json")
            L.append(json.dumps(c.get("situation"), ensure_ascii=False, indent=1))
            L.append("```")
            L.append("outcome（事后，只给核销）：")
            L.append("```json")
            L.append(json.dumps(c.get("outcome"), ensure_ascii=False, indent=1))
            L.append("```")
        for c in (b.get("daily_only") or []):
            L.append("")
            L.append(f"- [daily_only] {c.get('code')} {c.get('name')} {c.get('side')} first_t={c.get('first_t')}：只能做日线级规则，不得当盘中情境")
        L.append("")
    return "\n".join(L)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--ledgers", default=DEFAULT_LEDGERS)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    ledgers = [x.strip() for x in a.ledgers.split(",") if x.strip()]
    out = Path(a.out) if a.out else ROOT / "results" / "redistill" / "asof_cards" / a.date
    out.mkdir(parents=True, exist_ok=True)
    buckets = build(a.date, ledgers)
    (out / "cards.json").write_text(json.dumps(buckets, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "cards.md").write_text(to_md(a.date, buckets), encoding="utf-8")
    print(f"{a.date} → {out/'cards.md'}")
    for k, v in buckets.items():
        print(f"  {k}: cards={len(v.get('cards') or [])} daily_only={len(v.get('daily_only') or [])}")


if __name__ == "__main__":
    main()
