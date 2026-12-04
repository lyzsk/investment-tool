# -*- coding: utf-8 -*-
"""daily_pool_signal_review.py — check md 固定收尾：采集池/盯盘池/信号 三项日审（零 token）。

读：collect_pool.json / picker_changes.jsonl / push_log.jsonl / card_log.jsonl / check_md_stance.json / watchlist_*.json
写：results/_live/<D>/pool_signal_review.md；并把同名小节追加/替换到 md/2026S4/<D>.md
"""
import argparse, json, re
from collections import Counter
from pathlib import Path

ROOT = Path(r"C:/Users/admin/dev/investment-tool")
LIVE = ROOT / "results" / "_live"


def count_lines(p):
    if not p.exists():
        return 0
    return sum(1 for l in p.open(encoding="utf-8", errors="replace") if l.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    D = a.date
    live = LIVE / D
    pool = {}
    p = live / "collect_pool.json"
    if p.exists():
        try:
            pool = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            pool = {}
    codes = [str(x)[-6:] for x in (pool.get("codes") or [])]
    tiers = Counter(str(v) for v in (pool.get("tiers") or {}).values())
    pick = count_lines(live / "picker_changes.jsonl")
    push = count_lines(live / "push_log.jsonl")
    card = count_lines(live / "card_log.jsonl")
    st = {}
    p = live / "check_md_stance.json"
    if p.exists():
        try:
            st = json.loads(p.read_text(encoding="utf-8")).get("stocks") or {}
        except ValueError:
            st = {}
    states = Counter((v or {}).get("stance") for v in st.values())
    # cards by state/source
    cs = Counter()
    if (live / "push_log.jsonl").exists():
        for l in (live / "push_log.jsonl").open(encoding="utf-8"):
            try:
                o = json.loads(l)
            except ValueError:
                continue
            for s in o.get("signals") or []:
                if s.get("action") != "buy":
                    continue
                m = re.search(r"【(买入|等回踩|不买入)】", o.get("text") or "")
                cs[m.group(1) if m else "?"] += 1
    # latest watchlist <= D
    wl = None
    for f in sorted((ROOT / "scripts/services/liveline/internal").glob("watchlist_2026*.json")):
        if f.stem.split("_")[-1] <= D.replace("-", ""):
            wl = f
    wln = 0
    if wl:
        try:
            wln = len(json.loads(wl.read_text(encoding="utf-8")).get("items") or [])
        except ValueError:
            wln = 0
    lines = [f"# {D} 池子/信号复盘（check md 自动）", "",
             "## 采集池",
             f"- collect_pool：{len(codes)} 只；tiers {dict(tiers)}",
             f"- 最新自选池：{wl.name if wl else '无'}，{wln} 项",
             "", "## 盯盘池",
             f"- picker_changes：{pick} 条",
             "", "## 信号",
             f"- push_log：{push} 条；card_log：{card} 条",
             f"- push 三态：{dict(cs)}",
             f"- check-md stance：{len(st)} 只 {dict(states)}",
             "", "## 规则状态",
             "- live 新规则：N6/N7/N8/L1/T91/Z1/Q1；24 条导师 setup=shadow，不推买入。",
             "- 采集池 T3 已含 LHB T-1 净买（最多60）；Picker 已加 LHB/板高/刘忆青/芷影/量化/竞价 gap 分。",
             ""]
    txt = "\n".join(lines)
    live.mkdir(parents=True, exist_ok=True)
    (live / "pool_signal_review.md").write_text(txt, encoding="utf-8")
    # append/replace in daily md
    md = ROOT / "md" / "2026S4" / f"{D}.md"
    if md.exists():
        body = md.read_text(encoding="utf-8")
        marker = "## 池子/信号复盘（自动）"
        if marker in body:
            body = body.split(marker)[0].rstrip() + "\n\n" + marker + "\n\n" + txt.split("\n", 1)[1].strip() + "\n"
        else:
            body = body.rstrip() + "\n\n" + marker + "\n\n" + txt.split("\n", 1)[1].strip() + "\n"
        md.write_text(body, encoding="utf-8")
    print("WROTE", live / "pool_signal_review.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
