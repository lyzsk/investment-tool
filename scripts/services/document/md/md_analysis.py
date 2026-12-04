# -*- coding: utf-8 -*-
"""md_analysis.py — 解析 md 涨停分析章节（2026-11-09 晚；零 token）

md 结构（md/2026S4/<D>.md）：
  ## 涨停分析
  ### 机器人概念
  **归因：** 11月4日，苹果团队在 arXiv 发布 HALO...
  | 股票名称 | 板数 | 涨跌幅 | 涨停时间 | 上涨逻辑 |
  | 华培动力 <br>603121 | 首板 | 10.01% | 09:32 | 机器人传感器 |

接口：
  parse(D) -> {题材: {"归因": str, "个股": [{name, code, board, pct, seal_t, logic}]}}
  themes(D) -> 题材列表（按涨停家数降序）
用法：python md_analysis.py --date 2026-11-09
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MD_DIR = ROOT / "md" / "2026S4"

RE_SEC = re.compile(r"^###\s+(.+)$")
RE_ROW = re.compile(r"^\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|")
RE_CODE = re.compile(r"(\d{6})")


def _clean(s):
    return re.sub(r"<br\s*/?>", " ", s or "").strip()


def parse(D):
    f = MD_DIR / f"{D}.md"
    if not f.exists():
        return {}
    lines = f.read_text(encoding="utf-8").splitlines()
    # 找"## 涨停分析"到下一个 "## " 之间
    start = None
    for i, l in enumerate(lines):
        if l.strip() == "## 涨停分析":
            start = i
            break
    if start is None:
        return {}
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## ") and not lines[i].startswith("### "):
            end = i
            break
    out = {}
    cur = None
    for l in lines[start + 1:end]:
        m = RE_SEC.match(l.strip())
        if m:
            cur = {"归因": "", "个股": []}
            out[m.group(1).strip()] = cur
            continue
        if cur is None:
            continue
        s = l.strip()
        if s.startswith("**归因"):
            cur["归因"] = s
            continue
        if not s.startswith("|") or "---" in s or "股票名称" in s:
            continue
        m2 = RE_ROW.match(s)
        if not m2:
            continue
        name_raw, board, pct, seal_t, logic = [x.strip() for x in m2.groups()]
        mc = RE_CODE.search(name_raw)
        code = mc.group(1) if mc else ""
        name = _clean(name_raw.replace(code, "")).strip()
        cur["个股"].append({"name": name, "code": code, "board": board, "pct": pct, "seal_t": seal_t, "logic": logic})
    return out


def themes(D):
    d = parse(D)
    return sorted(d.items(), key=lambda kv: -len(kv[1]["个股"]))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    r = parse(a.date)
    print(f"{a.date}: {len(r)} 个题材")
    for t, v in themes(a.date):
        print(f"  {t}: {len(v['个股'])} 只 | {v['归因'][:60]}")
        for x in v["个股"][:3]:
            print(f"    {x['name']}({x['code']}) {x['board']} {x['pct']} {x['seal_t']} {x['logic']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
