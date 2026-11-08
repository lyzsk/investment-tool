# -*- coding: utf-8 -*-
"""backfill_dimensions.py — 给旧 rules.md 机械补「五维卡」（11/2 用户令）。

只从规则文本里真实出现的 个股代码+日期 生成；没有个股/日期/盘口/情境的写无数据，不伪造。
五维=主线地位/先后手/竞价13档/预期方向/票型（knowledge/dimensions.py 机械生成）。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/document/md/backfill_dimensions.py --skills zhiyingjuexin,liuyiqing [--all] [--dry]
"""
import argparse
import datetime as dt
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "ontology" / "knowledge")]
import dimensions as DM  # noqa: E402

MARK = "五维卡(机械补"


def dates_of(body):
    full = re.findall(r"(20\d\d)-(\d\d)-(\d\d)", body)
    if full:
        return [f"{y}-{m}-{d}" for y, m, d in full]
    short = re.findall(r"(?<!\d)(\d\d)-(\d\d)(?!\d)", body)
    return [f"2026-{m}-{d}" for m, d in short if 1 <= int(m) <= 12 and 1 <= int(d) <= 31]


def codes_of(body):
    return list(dict.fromkeys(re.findall(r"(?<!\d)(\d{6})(?!\d)", body)))


def card(body):
    codes = codes_of(body)
    days = dates_of(body)
    if not codes:
        return "- **五维卡(机械补)**: 本条没有绑定个股=不得互引/不得当同型案例; 情境=无数据(原文未给)"
    code = codes[0]
    day = days[-1] if days else None
    if not day:
        return f"- **五维卡(机械补)**: 个股={code}; 日期=无数据(原文未给); 五维=无数据, 不得互引"
    try:
        dims, _ = DM.build(day, code)
    except Exception as e:  # 数据缺失只标无数据
        return f"- **五维卡(机械补)**: 个股={code} 日期={day}; 生成失败={type(e).__name__}(数据缺口), 不得互引"
    return (f"- **五维卡(机械补)**: 个股={code} 日期={day} · 主线地位={dims['mainline_role']} · 先后手={dims['hand']} · "
            f"竞价13档={dims['auction_bin13']} · 预期方向={dims['expected_dir']} · 票型={dims['pattern']} · "
            f"周期={dims['cycle_stage']} · 题材={','.join(dims['theme']) or '无数据'}; 盘口/情境缺的字段=无数据, 不得补写")


def process(path, dry):
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"(?m)^(### [A-Z]{1,2}\d+[^\n]*)$", text)
    n = 0
    out = [parts[0]]
    for i in range(1, len(parts) - 1, 2):
        h, b = parts[i], parts[i + 1]
        if MARK not in b:
            b = b.rstrip("\n") + "\n" + card(b) + "\n"
            n += 1
        out += [h, b]
    new = "".join(out)
    if not dry and new != text:
        bak = ROOT / "scripts" / "temp" / "rules_bak_1102" / path.parent.parent.name
        bak.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, bak / path.name)
        path.write_text(new, encoding="utf-8")
    return n


def prune(path, dry):
    """11/2 用户令：原文无个股/无日期的低质量规则整块去掉（先备份，可恢复）。"""
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"(?m)^(### [A-Z]{1,2}\d+[^\n]*)$", text)
    out = [parts[0]]
    dropped = []
    for i in range(1, len(parts) - 1, 2):
        h, b = parts[i], parts[i + 1]
        if "本条没有绑定个股" in b or "日期=无数据(原文未给)" in b:
            dropped.append(h.strip())
            continue
        out += [h, b]
    if not dry and dropped:
        bak = ROOT / "scripts" / "temp" / "rules_bak_1102" / path.parent.parent.name
        bak.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, bak / (path.stem + "_prune前.md"))
        path.write_text("".join(out), encoding="utf-8")
    return dropped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills", default="zhiyingjuexin,liuyiqing")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--prune", action="store_true", help="删除无个股/无日期的低质量规则块(11/2 用户令)")
    a = ap.parse_args()
    skills = [d.name[:-6] for d in (ROOT / "skills").glob("*-skill")] if a.all else a.skills.split(",")
    for sk in skills:
        f = ROOT / "skills" / f"{sk}-skill" / "persona" / "rules.md"
        if not f.exists():
            continue
        if a.prune:
            dropped = prune(f, a.dry)
            print(f"{sk}: 删除低质量规则 {len(dropped)} 条{'(dry)' if a.dry else ''} {dropped[:8]}")
            continue
        n = process(f, a.dry)
        print(f"{sk}: 补五维卡 {n} 条{'(dry)' if a.dry else ''}")


if __name__ == "__main__":
    main()
