# -*- coding: utf-8 -*-
"""业绩涨停票的题材叠加（11/2 用户令：桂林三金 md 只写"业绩"，实际中药+医药共振）。

读当日 md `### 业绩超预期` 表的票 → topology.jsonl 的行业(ind)/主概念(main)/同概念邻居 +
该票近 20 日在涨停分析里出现过的题材（md 历史，不只今天）。在业绩节后插入幂等补充段「业绩票题材叠加」。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/document/md/theme_overlay.py --date 2026-11-02
"""
import argparse
import datetime as dt
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MARK = "### 业绩票题材叠加(机械补充)"


def md_path(day):
    y, m, _ = day.split("-")
    return ROOT / "md" / f"{y}S{(int(m) - 1) // 3 + 1}" / f"{day}.md"


def topo(day):
    out = {}
    f = ROOT / "downloads" / "market" / day / "topology.jsonl"
    if not f.exists():
        return out
    for l in f.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("c"):
            out[r["c"]] = r
    return out


def history_themes(day, code, name):
    """近 20 个已写 md 的交易日里，该票在涨停分析出现时的题材节名；只认题材节，非题材节一律排除。"""
    SKIP = ("ST", "龙虎榜", "同花顺", "bilibili", "微信公众号", "盘前", "其他", "复盘", "持仓", "财联社", "午评", "收评", "晚报", "早报")
    out = []
    for f in sorted((ROOT / "md").glob("*/20*.md"), reverse=True):
        d = f.name[:10]
        if d >= day or not re.match(r"20\d\d-\d\d-\d\d", d):
            continue
        try:
            t = f.read_text(encoding="utf-8")
        except OSError:
            continue
        for m in re.finditer(r"### ([^\n]+)\n([\s\S]*?)(?=\n### |\Z)", t):
            if re.search(rf"\b{code}\b|{re.escape(name)}", m.group(2)):
                th = m.group(1).strip()
                if th not in ("业绩超预期",) and not any(s in th for s in SKIP) and th not in out:
                    out.append(th)
        if len(out) >= 4:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    a = ap.parse_args()
    f = md_path(a.date)
    if not f.exists():
        print("当日 md 不存在")
        return 1
    text = f.read_text(encoding="utf-8")
    m = re.search(r"### 业绩超预期\n([\s\S]*?)(?=\n### |\Z)", text)
    if not m:
        print("当日无业绩超预期节")
        return 0
    tp = topo(a.date)
    lines = [MARK, "", "> 机械补充：业绩只是归因之一，叠加题材=topology 行业/主概念 + 近 20 日涨停分析出现过的题材；查不到写无数据，不编造。", ""]
    n = 0
    for row in re.finditer(r"\|\s*([一-龥A-Za-z*]+)\s*(?:<br>)?\s*(\d{6})\s*\|", m.group(1)):
        name, code = row.group(1), row.group(2)
        t = tp.get(code) or {}
        hist = history_themes(a.date, code, name)
        ind = t.get("ind") or "无数据"
        main_ = t.get("main") or "无数据"
        lines.append(f"- **{name}({code})**：行业={ind}；当日主概念={main_}；近 20 日涨停分析题材={'、'.join(hist) if hist else '无数据'}")
        n += 1
    block = "\n".join(lines) + "\n"
    if MARK in text:
        text = re.sub(re.escape(MARK) + r"[\s\S]*?(?=\n### |\Z)", block + "\n", text, count=1)
    else:
        text = text[:m.end(1)] + "\n" + block + text[m.end(1):]
    f.write_text(text, encoding="utf-8")
    print(f"业绩票题材叠加 {n} 只 → {f}")
    print(block[:1200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
