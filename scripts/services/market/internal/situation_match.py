# -*- coding: utf-8 -*-
"""situation_match.py — market-skill 规则按情境倒序检索 top-k（零 token，只读）

为什么: rules_index.md 之前把 ⏱验MM-DD 放主显示, 模型容易把"最近证据日"当主键; 用户 11/11 定:
  规则主体 = 情境 → 动作; 截至日只做元数据; 且要能联想"去年/前年同月同情境资金喜欢做什么",
  不能因为 as-of 把历史切掉。

输入:
  --query '{"season":"11月","emotion":"发酵","theme":"主线","board":"2板","timing":"早盘","market":"涨停85家","pattern":"二波新高"}'
  --date 2026-11-11        # 可选: 自动补 season=11月 + 读取去年同月同日的 md 历史题材
  --top 5
  --rules skills/market-skill/persona/rules.md

输出 JSON:
  {query, rules:[{id,score,title,action,situation,matched,excluded,line}], history:[{date,themes,top_board}], data_gaps}

规则卡来源: rules.md 每条 `- **情境卡**: `{json}``; 没有卡的旧规则仍可被 title/action 关键词匹配(低权重).
历史来源: md/<季度>/<去年同月同日>.md 的「## 涨停梯队 / ## 涨停概念 / ## 涨停分析」; 只读 md, 不查业务库.
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RULES = ROOT / "skills" / "market-skill" / "persona" / "rules.md"
MD = ROOT / "md"
BASE_W = {"season": 0.20, "timing": 0.25, "board": 0.20, "pattern": 0.20, "market": 0.10,
          "theme": 0.03, "emotion": 0.02, "catalyst": 0.10, "mystic": 0.10}
DEFAULT_W = 0.10   # 未知情境维度（Q3/玄学/新因子）自动纳入，权重后续用样本外校准
SYN = {"Q3财报": ["三季报", "业绩"], "Q3季报": ["三季报", "业绩"], "三季报": ["三季报", "业绩"],
       "玄学": ["玄学", "字辈", "谐音", "羊"], "字辈": ["字辈", "羊", "yang"]}
CARD_RE = re.compile(r"^\s*-\s*\*\*情境卡\*\*[:：]\s*`([^`]+)`")
HEAD_RE = re.compile(r"^###\s+([A-Z]+\d+)\s+(.*)$")


def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [str(v)]


def _hit(qv, values):
    """查询值 vs 卡值：双向包含（'高位9板' 命中 '高位'；'T+1开盘' 精确）"""
    for q in _as_list(qv):
        q = str(q).strip()
        if not q:
            continue
        for v in values or []:
            v = str(v).strip()
            if not v:
                continue
            if v == "任意" or q == v or q in v or v in q:
                return True
    return False


def load_rules(path=DEFAULT_RULES):
    text = Path(path).read_text(encoding="utf-8")
    lines = text.splitlines()
    out = []
    cur = None
    for i, line in enumerate(lines, 1):
        m = HEAD_RE.match(line)
        if m:
            if cur:
                out.append(cur)
            cur = {"id": m.group(1), "title": m.group(2).strip(), "line": i, "situation": None,
                   "action": "", "card": None}
            continue
        if not cur:
            continue
        cm = CARD_RE.match(line)
        if cm:
            try:
                cur["card"] = json.loads(cm.group(1))
            except ValueError:
                cur["card"] = None
            continue
        if line.startswith("- 规则:") or line.startswith("- 规则："):
            cur["action"] = line.split(":", 1)[-1].split("：", 1)[-1].strip()
    if cur:
        out.append(cur)
    return out


def score_rule(rule, query):
    card = rule.get("card") or {}
    total, matched, excluded = 0.0, [], []
    for k, qv in query.items():
        if k == "exclude" or qv is None:
            continue
        w = BASE_W.get(k, DEFAULT_W)
        vals = card.get(k) or []
        if vals and _hit(qv, vals):
            total += w
            matched.append(k)
        if _hit(qv, card.get("exclude") or []):
            total -= 0.5
            excluded.append(k)
    # 没有卡: 用 title/action 关键词兜底（低权重）
    if not card:
        blob = (rule.get("title") or "") + " " + (rule.get("action") or "")
        for k in ("timing", "board", "pattern", "market"):
            qv = query.get(k)
            if qv and any(str(x) in blob for x in _as_list(qv)):
                total += BASE_W[k] * 0.5
                matched.append(k + "(text)")
    return round(total, 4), matched, excluded


def _theme_sections(text):
    """返回当前 md 的题材计数：兼容 2025『## 涨停概念 / ### 光伏(11)』与 2026『## 涨停分析 / ### 机器人概念 + 表格』"""
    lines = text.splitlines()
    themes = []
    in_concept = False
    in_analysis = False
    cur = None
    for line in lines:
        if line.startswith("## "):
            in_concept = line.strip() == "## 涨停概念"
            in_analysis = line.strip() == "## 涨停分析"
            cur = None
            continue
        if not (in_concept or in_analysis):
            continue
        m = re.match(r"^###\s+(.+?)(?:\((\d+)\))?\s*$", line.strip())
        if m:
            name = m.group(1).strip()
            cnt = int(m.group(2)) if m.group(2) else 0
            cur = {"name": name, "count": cnt}
            themes.append(cur)
            continue
        if cur and in_analysis and line.startswith("|") and re.search(r"\d{6}", line):
            cur["count"] += 1
    return themes


def _top_board(text):
    m = re.search(r"最高\s*([0-9]+\s*天\s*[0-9]+\s*板)", text)
    if m:
        return m.group(1)
    m = re.search(r"^- \*\*([0-9]+\s*天\s*[0-9]+\s*板)", text, re.M)
    if m:
        return m.group(1)
    m = re.search(r"^- \*\*([0-9]+\s*板)", text, re.M)
    return m.group(1) if m else ""


def _keyword_hits(files, query):
    """同月 md 里按 catalyst/mystic/market 搜关键词（Q3财报→三季报/业绩；玄学→字辈/羊/yang）"""
    keys = [k for k in ("catalyst", "mystic", "market") if query.get(k)]
    out, seen = [], set()
    for p in files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for k in keys:
            for v in _as_list(query[k]):
                if not v or v == "任意":
                    continue
                for alt in SYN.get(str(v), [str(v)]):
                    for line in text.splitlines():
                        if alt in line:
                            key = (p.stem, k, str(v), alt)
                            if key not in seen:
                                seen.add(key)
                                out.append({"date": p.stem, "key": k, "value": str(v), "match": alt,
                                            "snippet": line.strip()[:160]})
                            break
    return out[:10]


def history_for(date_str, max_years=3, query=None):
    """去年/前年同月同日（没有同日就用同月最早一天）；同月文件里再搜 catalyst/mystic/market 关键词；只读 md"""
    if not date_str:
        return [], []
    d = dt.date.fromisoformat(date_str)
    hist, gaps = [], []
    for back in range(1, max_years + 1):
        y = d.year - back
        same = sorted(MD.glob(f"*/{y}-{d.month:02d}-{d.day:02d}.md"))
        month_files = sorted(MD.glob(f"*/{y}-{d.month:02d}-*.md"))
        cand = same or month_files
        if not cand:
            gaps.append(f"{y}-{d.month:02d}: 无 md 归档")
            continue
        p = cand[0]
        text = p.read_text(encoding="utf-8", errors="replace")
        themes = sorted(_theme_sections(text), key=lambda x: -x["count"])[:10]
        hist.append({"date": p.stem, "themes": themes, "top_board": _top_board(text),
                     "keyword_hits": _keyword_hits(month_files or [p], query or {})})
    return hist, gaps


def run(query, date_str=None, top=5, rules_path=DEFAULT_RULES):
    if date_str and "season" not in query:
        try:
            query["season"] = f"{dt.date.fromisoformat(date_str).month}月"
        except ValueError:
            pass
    rules = load_rules(rules_path)
    scored = []
    for r in rules:
        s, matched, excluded = score_rule(r, query)
        scored.append({"id": r["id"], "score": s, "title": r["title"], "action": r["action"],
                       "situation": r.get("card"), "matched": matched, "excluded": excluded,
                       "line": r["line"]})
    scored.sort(key=lambda x: (-x["score"], x["id"]))
    hist, gaps = history_for(date_str, query=query)
    return {"query": query, "rules": scored[:top], "history": hist, "data_gaps": gaps}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", default="{}", help="情境 JSON")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD; 自动补 season 并读去年同月同日 md")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--rules", default=str(DEFAULT_RULES))
    a = ap.parse_args()
    try:
        q = json.loads(a.query)
        assert isinstance(q, dict)
    except (ValueError, AssertionError):
        print(json.dumps({"ok": False, "error": "--query 需 JSON object"}, ensure_ascii=False))
        return 2
    out = run(q, a.date, a.top, a.rules)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
