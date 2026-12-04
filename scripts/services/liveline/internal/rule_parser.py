# -*- coding: utf-8 -*-
"""rule_parser.py — 把 skills/*/persona/rules_index.md 解析成机器可读规则库(11/7 建, 零 token)

为什么: signal 判决要用沉淀的 skill 规则, 但 rules.md 是自然语言、且禁止全量读。
rules_index.md 已经是半结构化索引(B3 生成): `- 编号 状态 标题｜元信息 → 正文 [→正文](rules.md#Lxx)`。
本脚本只解析索引, 不读 rules.md 正文; 正文用 link 行号按需查。

输出 results/_live/rule_index.jsonl, 每行:
  {skill, rule_id, status, title, meta, situation, action, evidence, link, line_no, rule_class, source}

字段口径:
  status   ✅=已验证 / ⏳=待验证 / ❌=已证伪
  situation 规则正视的"情境"文字(没有就空); 后续由 situation_tags 编译成可计算标签
  action   规则给出的动作/倾向(没有就空)
  meta     编号和标题之后的元信息(验证状态/日期/分级)
用法:
  python rule_parser.py --build
  python rule_parser.py --stats
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SKILLS = ROOT / "skills"
OUT = ROOT / "results" / "_live" / "rule_index.jsonl"

LINE_RE = re.compile(r"^-\s+([A-Z]+\d+)\s+(✅|⏳|❌)\s+(.*)$")
LINK_RE = re.compile(r"\[→正文\]\(([^)]+)\)")
CLASS_RE = re.compile(r"^-\s+([A-Z]+)\d+")


def _cut(s, marks):
    """在 s 里找最早的 marks 之一, 返回 (前, 标记, 后)"""
    pos = [(s.find(m), m) for m in marks if s.find(m) >= 0]
    if not pos:
        return s, "", ""
    i, m = min(pos)
    return s[:i], m, s[i + len(m):]


def _clean(s):
    return re.sub(r"\s+", " ", (s or "").strip()).strip("；;，, ")


def parse_line(line, skill, line_no):
    m = LINE_RE.match(line.strip())
    if not m:
        return None
    rule_id, status, rest = m.group(1), m.group(2), m.group(3)
    link = ""
    lm = LINK_RE.search(rest)
    if lm:
        link = lm.group(1)
        rest = rest[:lm.start()].rstrip()
    # 标题: 第一个 ｜ 之前; 元信息: 第一个 ｜ 之后到 → 之前
    head, bar, tail = _cut(rest, ("｜",))
    title = _clean(head)
    meta = ""
    body = tail
    if bar:
        meta, arrow, body = _cut(tail, ("→", "→ ", "->"))
        meta = _clean(meta)
    else:
        body = tail
    # 正文里抽情境 / 动作 / 证据
    situation, action, evidence = "", "", ""
    raw_body = _clean(body)
    # 11/11 用户令: market-skill 新索引 = 情境在前、标题/动作在后、⏱ 降为末尾元数据
    market_sit = head.startswith("情境:") or head.startswith("情境：")
    if market_sit:
        situation = _clean(re.split(r"[:：]", head, maxsplit=1)[1])
        tm = re.match(r"标题[:：]\s*(.*)", meta)
        if tm:
            title = _clean(tm.group(1))
        am = re.match(r"\s*动作[:：]\s*(.*)", body)
        if am:
            action = _clean(re.split(r"\(⏱", am.group(1), maxsplit=1)[0])
        mm = re.search(r"\((⏱[^)]*)\)", body)
        if mm:
            meta = mm.group(1)
    # 情境: 显式 "情境:" 优先; 否则用 "规则:" 前的内容
    if not market_sit and ("情境:" in body or "情境：" in body):
        s = re.split(r"情境[:：]", body, maxsplit=1)[1]
        situation = _clean(re.split(r"[；;]|→|规则[:：]|证据[:：]", s, maxsplit=1)[0])
    if not market_sit and ("规则:" in body or "规则：" in body):
        a = re.split(r"规则[:：]", body, maxsplit=1)[1]
        action = _clean(re.split(r"[；;]|证据[:：]|触发|置信度|统计面", a, maxsplit=1)[0])
    elif not market_sit and body:
        action = _clean(re.split(r"[；;]|证据[:：]", body, maxsplit=1)[0])[:300]
    if not market_sit and ("证据:" in body or "证据：" in body):
        e = re.split(r"证据[:：]", body, maxsplit=1)[1]
        evidence = _clean(re.split(r"\[→正文\]", e, maxsplit=1)[0])[:300]
    return {
        "skill": skill,
        "rule_id": rule_id,
        "status": status,
        "title": title,
        "meta": meta,
        "situation": situation,
        "action": action,
        "evidence": evidence,
        "link": link,
        "line_no": line_no,
        "rule_class": rule_id[:1],
        "source": f"skills/{skill}/persona/rules_index.md",
    }


def parse_file(path, skill):
    out = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        r = parse_line(line, skill, i)
        if r:
            out.append(r)
    return out


def parse_all(skills_dir=SKILLS):
    rows = []
    for idx in sorted(Path(skills_dir).glob("*/persona/rules_index.md")):
        skill = idx.parent.parent.name
        rows.extend(parse_file(idx, skill))
    return rows


def write(rows, out=OUT):
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return out


def stats(rows):
    by_skill, by_status, by_class = {}, {}, {}
    for r in rows:
        by_skill[r["skill"]] = by_skill.get(r["skill"], 0) + 1
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        by_class[r["rule_class"]] = by_class.get(r["rule_class"], 0) + 1
    return {"total": len(rows), "by_skill": by_skill, "by_status": by_status, "by_class": by_class}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    rows = parse_all()
    if a.build or not a.stats:
        p = write(rows)
        print(f"[rule_parser] 写入 {p} ({len(rows)} 条)")
    if a.stats:
        print(json.dumps(stats(rows), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
