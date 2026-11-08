# -*- coding: utf-8 -*-
"""context_card.py — 五个优先 skill 的“情境卡”（2026-11-04；零 token）

不是规则卡，是**样本可检索性卡**：这批样本到底带不带情境、能支持哪一层检索、缺什么。
输出 results/mentor_context/<ledger>.md + summary.md。
"""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "results" / "mentor_context"
SKILLS = ("taoge", "lubenyuan", "zhiyingjuexin", "buchitudou0", "liuyiqing")
KEYS = ("theme", "auction_bin13", "pattern", "mainline_role", "expected_dir")


def _known(v):
    return v not in (None, "", [], {}, "无数据", "未知")


def load(ledger):
    p = ROOT / "skills" / f"{ledger}-skill" / "persona" / "samples.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def card(ledger, rows):
    dims = [r.get("dimensions") or {} for r in rows]
    n = len(rows)
    have = {k: sum(1 for d in dims if _known(d.get(k))) for k in KEYS}
    full = sum(1 for d in dims if all(_known(d.get(k)) for k in KEYS))
    partial = sum(1 for d in dims if sum(1 for k in KEYS if _known(d.get(k))) >= 2 and not all(_known(d.get(k)) for k in KEYS))
    patterns = Counter(str(d.get("pattern") or "无数据") for d in dims)
    themes = Counter()
    for d in dims:
        for t in d.get("theme") or []:
            themes[str(t)] += 1
    dates = sorted(r.get("date") for r in rows if r.get("date"))
    L = [f"# {ledger} 情境卡", "",
         f"- 样本 n={n}，日期 {dates[0] if dates else '-'} ~ {dates[-1] if dates else '-'}",
         f"- 全情境（theme+auction+pattern+主线+预期）: **{full}/{n}** · 部分情境（≥2 维）: **{partial}/{n}**",
         "- 分维覆盖: " + " · ".join(f"{k} {have[k]}/{n}" for k in KEYS),
         "", "## 票型", ""]
    for k, v in patterns.most_common(10):
        L.append(f"- {k}: {v}")
    L += ["", "## 题材（top 15）", ""]
    L += [f"- {k}: {v}" for k, v in themes.most_common(15)] or ["- 无（样本没有题材维度）"]
    L += ["", "## 检索建议", "",
          f"- same_context 可用样本上限 = {full}；不足时 `similar.py` 走 partial_context（已知维≥2）或 pattern_only（标差异），不冒充同情境。",
          "- theme/auction 是稀疏源：md 题材表只覆盖进涨停分析的票；竞价文件只覆盖 2026-10-12 起，老样本不能硬补。",
          "- 这份卡只看样本可检索性，不代表规则收益；收益见各 persona 的 rules/cases 和 T+1 表。"]
    return "\n".join(L) + "\n", {"ledger": ledger, "n": n, "full": full, "partial": partial, **have,
                                "dates": [dates[0], dates[-1]] if dates else []}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = []
    for sk in SKILLS:
        rows = load(sk)
        text, meta = card(sk, rows)
        (OUT / f"{sk}.md").write_text(text, encoding="utf-8")
        summary.append(meta)
        print(f"{sk}: n={meta['n']} full={meta['full']} partial={meta['partial']} "
              f"theme={meta['theme']} auction={meta['auction_bin13']} pattern={meta['pattern']}")
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    L = ["# 五 skill 情境卡汇总", "", "| skill | n | full | partial | theme | auction | pattern |", "|---|---:|---:|---:|---:|---:|---:|"]
    for m in summary:
        L.append(f"| {m['ledger']} | {m['n']} | {m['full']} | {m['partial']} | {m['theme']} | {m['auction_bin13']} | {m['pattern']} |")
    L += ["", "口径：full=五个维度都有；partial=至少 2 维；theme/auction 稀疏是源覆盖限制，不是脚本没跑。"]
    (OUT / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("→", OUT.relative_to(ROOT))


if __name__ == "__main__":
    if hasattr(__import__("sys").stdout, "reconfigure"):
        __import__("sys").stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
