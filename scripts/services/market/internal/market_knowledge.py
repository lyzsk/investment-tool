# -*- coding: utf-8 -*-
"""market_knowledge.py — market-skill 统一语义层（2026-11-13 建，零 token）

为什么：market-skill 的 M / KD / KS / U 分散在 3 个 md，消费者各读各的：
  - 盘中信号只读 rules_index（只有 M1~M4，且 state=⏳ 就被过滤）；
  - 自选卡 / 聚焦 / 沉淀完全不读 market-skill；
  - 同一个概念没有统一的语义标签，跨模块引用只能靠字符串。
本模块把 3 个文件解析成一份带语义标签的 JSONL，并提供 match / brief：
  - M   : rules.md 的 情境卡（结构化 JSON）+ 标题/动作
  - KD  : kline_rules.md 的定义（箱体/威科夫/蜡烛/缠论/波浪）
  - KS  : kline_rules.md 的统计结论（带 n / 置信 / 截至）
  - U   : user_found.md 的用户发现（假设，多数待核销）

输出：results/_live/market_knowledge.jsonl
  {id, family, kind, status, title, rule, action, situation, tags, evidence,
   source, line, polarity}

用法：
  python market_knowledge.py --build
  python market_knowledge.py --stats
  python market_knowledge.py --query '{"market":"涨停≥100家","emotion":"高位分化","board":"二板","timing":"次日接力"}'
  python market_knowledge.py --selftest
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / "skills" / "market-skill" / "persona"
OUT = ROOT / "results" / "_live" / "market_knowledge.jsonl"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import situation_match as SM  # noqa: E402

HEAD = re.compile(r"^###\s+(M|KD|KS|U)(\d+)\s+(.+)$")
BRACKET = re.compile(r"^(.*?)\s*\[([^\]]*)\]\s*$")
CARD = re.compile(r"情境卡\**\s*[:：]\s*`([^`]+)`")
N_RE = re.compile(r"(?:n|样本)\s*[=:：]?\s*([0-9][0-9,]*)", re.I)
CONF_RE = re.compile(r"置信\s*[:：]?\s*([^\n，。;；]{1,24})")
ASOF_RE = re.compile(r"截至\s*[:：]?\s*([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{2}-[0-9]{2})")

# 受控标签：跨模块只认这一套；新增标签要改这里
TAGS = (
    "涨停", "炸板", "断板", "跌停", "跌停失败", "低吸", "追高", "竞价", "尾盘",
    "回封", "连板", "首板", "二板", "三板", "高位", "主线", "支线", "退潮",
    "发酵", "高潮", "分歧", "一字", "T字", "地天", "反包", "溢价", "异动",
    "绕异动", "转债", "妖债", "箱体", "缺口", "长阳", "放量", "缩量", "深V",
    "高开", "低开", "换手", "成交额", "龙虎榜", "席位", "情绪", "题材",
    "龙头", "跟风", "补涨", "承接", "回踩", "反抽", "量化", "消息", "首板占比",
)
GENERIC = {"涨停", "题材", "情绪", "龙头", "跟风", "低吸", "追高", "承接", "回踩", "反抽"}


def _clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _blocks(path):
    """按 ### 规则头切块；遇到非规则 ### 小节就收口（U 文件里的〔市况快照〕）。"""
    if not path.exists():
        return []
    out, cur = [], None
    for i, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        m = HEAD.match(line.strip())
        if m:
            if cur:
                out.append(cur)
            cur = {"id": m.group(1) + m.group(2), "family": m.group(1), "line": i,
                   "heading": line.strip(), "body": []}
            continue
        if cur is not None:
            if line.startswith("### "):
                out.append(cur)
                cur = None
            else:
                cur["body"].append(line)
    if cur:
        out.append(cur)
    return out


def _parts(heading):
    rest = re.sub(r"^###\s+\S+\s+", "", heading).strip()
    m = BRACKET.match(rest)
    if m:
        return _clean(m.group(1)), _clean(m.group(2))
    return _clean(rest), ""


def _bullet(body, *names):
    for i, line in enumerate(body):
        s = line.strip()
        for n in names:
            if not (s.startswith(f"- {n}") or s.startswith(f"- **{n}**")):
                continue
            # 去掉 `- 规则:` / `- **时间状态**:` / `- 机械口径(10/25 暂定):` 这类标签
            tail = re.sub(rf"^-\s*\**{re.escape(n)}\**[^:：]*[:：]\s*", "", s)
            if tail == s:  # 没有冒号，至少去掉标签本身
                tail = re.sub(rf"^-\s*\**{re.escape(n)}\**\s*", "", s)
            out = [tail.strip()]
            for x in body[i + 1:]:
                if x.startswith("- "):   # 只在下一条顶层 bullet 处收口；缩进子 bullet 属于本条
                    break
                if x.strip():
                    out.append(x.strip())
            return _clean(" ".join(out))
    return ""


def _card(body):
    for line in body:
        if "情境卡" not in line:
            continue
        m = CARD.search(line)
        if not m:
            continue
        try:
            v = json.loads(m.group(1))
            return v if isinstance(v, dict) else None
        except ValueError:
            return None
    return None


def _evidence(text):
    ev = {}
    m = N_RE.search(text or "")
    if m:
        ev["n"] = int(m.group(1).replace(",", ""))
    m = CONF_RE.search(text or "")
    if m:
        ev["confidence"] = _clean(m.group(1))[:20]
    elif (text or "").strip()[:1] in ("高", "中", "低"):
        ev["confidence"] = (text or "").strip()[:1]
    m = ASOF_RE.search(text or "")
    if m:
        ev["asof"] = m.group(1)
    return ev


def _tags(text):
    return [t for t in TAGS if t in (text or "")]


def _status(text):
    if "❌" in text:
        return "❌"
    if "✅" in text:
        return "✅"
    if "假设" in text or "待核销" in text or "不自信" in text:
        return "假设"
    if "⏳" in text or "待" in text:
        return "⏳"
    return "⏳"


def _polarity(text, family):
    if family == "KD":
        return "definition"
    if any(w in text for w in ("亏", "跑输", "不是买点", "不要", "不接", "不做", "负期望", "避免", "风险", "证伪")):
        return "avoid"
    if any(w in text for w in ("买点", "低吸", "可以做", "跟进", "关注", "买入")):
        return "buy"
    return "watch"


def _one(block):
    title, bracket = _parts(block["heading"])
    body = block["body"]
    body_txt = "\n".join(body)
    rule = _bullet(body, "规则", "规则原文")
    action = _bullet(body, "动作", "规则", "机械口径")
    time_state = _bullet(body, "时间状态")
    evidence_txt = " ".join(x for x in (_bullet(body, "证据", "核销", "置信"), time_state, bracket) if x)
    card = _card(body)
    # 标签只从“规则本身”抽；time_state / 来源里常有别的票和情境词，不能当标签
    text_all = " ".join(x for x in (title, rule, action, json.dumps(card, ensure_ascii=False) if card else "") if x)
    rec = {
        "id": block["id"], "family": block["family"],
        "kind": {"M": "market_stat", "KD": "definition", "KS": "kline_stat", "U": "user_found"}[block["family"]],
        "status": _status(bracket + " " + body_txt),
        "title": title,
        "rule": (rule or title)[:2000],
        "action": (action or rule or title)[:2000],
        "situation": card or {},
        "tags": _tags(text_all),
        "evidence": _evidence(evidence_txt),
        "time_state": time_state[:300],
        "source": f"skills/market-skill/persona/{_file_of(block['family'])}",
        "line": block["line"],
        "polarity": _polarity(text_all, block["family"]),
    }
    return rec


def _file_of(family):
    return "rules.md" if family == "M" else "kline_rules.md" if family in ("KD", "KS") else "user_found.md"


_RULES = {"t": None, "rows": []}


def load(force=False):
    """按文件 mtime 缓存；返回全部规则（M/KD/KS/U）。"""
    paths = [SKILL / "rules.md", SKILL / "kline_rules.md", SKILL / "user_found.md"]
    key = tuple((str(p), p.stat().st_mtime_ns if p.exists() else 0) for p in paths)
    if not force and _RULES["t"] == key and _RULES["rows"]:
        return _RULES["rows"]
    rows = []
    for p in paths:
        for b in _blocks(p):
            try:
                rows.append(_one(b))
            except Exception as e:  # noqa: BLE001
                rows.append({"id": b.get("id", "?"), "family": b.get("family", "?"),
                             "kind": "parse_error", "status": "❌", "title": str(e)[:80],
                             "rule": "", "action": "", "situation": {}, "tags": [], "evidence": {},
                             "source": str(p.relative_to(ROOT)), "line": b.get("line", 0),
                             "polarity": "watch"})
    _RULES.update(t=key, rows=rows)
    return rows


VAL_SYN = {
    "2板": ["二板"], "二板": ["2板"], "3板": ["三板", "三板+"], "三板": ["3板"],
    "3板+": ["三板+"], "三板+": ["3板", "三板"], "炸板": ["盘中摸涨停未封"],
    "盘中摸涨停未封": ["炸板"], "断板": ["炸板"], "低吸": ["盘中低吸"],
    "盘中低吸": ["低吸"], "首板": ["首板"], "一字": ["一字板"],
}


def _expand(v):
    vals = list(v) if isinstance(v, (list, tuple, set)) else [v]
    out = []
    for x in vals:
        if x in (None, "", "任意", "未知", "无数据"):
            continue
        out.append(x)
        out.extend(VAL_SYN.get(str(x), []))
    return list(dict.fromkeys(out))


def _q(ctx):
    """把外部 ctx 映射成 situation_match 的查询键；只放已知值，不硬塞“任意”。"""
    ctx = ctx or {}
    q = {}
    for key, aliases in {
        "season": ("season",), "emotion": ("emotion", "market_stage", "theme_stage"),
        "theme": ("theme_role", "theme"), "board": ("board",),
        "timing": ("timing",), "market": ("market", "market_stage"),
        "catalyst": ("catalyst",), "mystic": ("mystic",),
        "pattern": ("pattern", "signal", "sig_name"),
    }.items():
        for a in aliases:
            v = _expand(ctx.get(a))
            if v:
                q[key] = v
                break
    # M 卡的 board 是“板状态”（首板/2板/炸板/断板），live 的 board 是高度；
    # pattern=炸板/断板 时同时补进 board，避免 M4 这类规则永远匹配不到。
    pats = " ".join(str(x) for x in q.get("pattern") or [])
    for state in ("炸板", "断板"):
        if state in pats and state not in (q.get("board") or []):
            q.setdefault("board", []).append(state)
    return q


def match(ctx, top=3, families=None):
    """按当前情境返回 top 条规则；M 用情境卡，KD/KS/U 用受控标签。
    ctx 例：{market:"涨停85家", emotion:"退潮", theme:"机器人", board:"2板",
            timing:"盘中低吸", pattern:"炸板", text:"炸板后回封"}"""
    rows = load()
    fams = set(families or ("M", "KD", "KS", "U"))
    q = _q(ctx)
    qtext = " ".join(str(x) for x in (ctx or {}).values() if isinstance(x, (str, int, float))) + " " + str((ctx or {}).get("text") or "")
    out = []
    for r in rows:
        if r["family"] not in fams:
            continue
        score, why = 0.0, []
        if r["family"] == "M":
            if q and r.get("situation"):
                score, matched, _ex = SM.score_rule(
                    {"card": r["situation"], "title": r["title"], "action": r["action"]}, q)
                why = list(matched)
                if score <= 0:
                    continue
        else:
            hits = [t for t in r.get("tags") or [] if t in qtext]
            specific = [t for t in hits if t not in GENERIC]
            need = 1 if (r["kind"] == "definition" or (ctx or {}).get("purpose") in ("distill", "card")) else 2
            if len(specific) < need:
                continue
            score = len(hits) * 0.5
            if r["kind"] == "definition":
                score *= 0.6  # 定义只作解释，不抢统计规则的权重
            if r["status"] == "✅":
                score += 0.25
            why = hits
        # 家族权重：M 是全市场统计主规则，KS 次之；U 是用户假设，KD 只作解释
        score *= {"M": 1.6, "KS": 1.2, "U": 1.0, "KD": 0.6}.get(r["family"], 1.0)
        if r["family"] == "M" and score < 0.8:
            continue  # 只命中“任意/市场”这类弱键的 M 规则不进 top-k，避免噪声
        out.append({**r, "score": round(score, 3), "why": why})
    out.sort(key=lambda x: (-x["score"], x["id"]))
    # 同 id 去重（理论上不会重复）
    seen, uniq = set(), []
    for r in out:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        uniq.append(r)
    return uniq[:top]


def _ev_txt(r):
    ev = r.get("evidence") or {}
    bits = []
    if ev.get("n"):
        bits.append(f"n={ev['n']}")
    if ev.get("confidence"):
        bits.append(f"置信{ev['confidence']}")
    if ev.get("asof"):
        bits.append(f"截至{ev['asof']}")
    return ("｜" + " · ".join(bits)) if bits else ""


def brief(ctx, top=3):
    """给 prompt/卡片用的紧凑文本；无匹配也明确说“没命中”，不硬套。"""
    rows = match(ctx, top=top)
    if not rows:
        return ["- 无匹配（当前情境没命中任何 M/KD/KS/U；不要硬套，按个股与导师规则）"]
    L = []
    for r in rows:
        L.append(f"- {r['id']} {r['status']} {r['title'][:90]}｜{(r['action'] or r['rule'])[:160]}{_ev_txt(r)}")
    return L


def stats():
    rows = load()
    from collections import Counter
    return {"total": len(rows),
            "by_family": dict(Counter(r["family"] for r in rows)),
            "by_status": dict(Counter(r["status"] for r in rows)),
            "by_kind": dict(Counter(r["kind"] for r in rows)),
            "with_card": sum(1 for r in rows if r.get("situation")),
            "with_n": sum(1 for r in rows if (r.get("evidence") or {}).get("n"))}


def build(out=OUT):
    rows = load(force=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return out, stats()


def selftest():
    rows = load(force=True)
    ids = {r["id"] for r in rows}
    assert {"M1", "M2", "M3", "M4"} <= ids, sorted(ids)[:20]
    assert any(x.startswith("KD") for x in ids) and any(x.startswith("KS") for x in ids)
    assert any(x.startswith("U") for x in ids)
    m1 = next(r for r in rows if r["id"] == "M1")
    assert m1["situation"] and "board" in m1["situation"], m1["situation"]
    m3 = match({"market": "涨停≥100家", "emotion": "高位分化", "board": "二板", "timing": "次日接力",
                "pattern": "涨停家数高位"}, top=5, families=("M",))
    assert any(r["id"] == "M3" for r in m3), [r["id"] for r in m3]
    z = match({"text": "炸板后回封，盘中低吸", "pattern": "炸板", "board": "炸板"}, top=5)
    assert z and any(r["family"] in ("M", "U", "KS") for r in z), [r["id"] for r in z]
    assert brief({"text": "箱体上沿突破"}) and brief({"text": "完全无关的文本"}), "brief 必须返回说明"
    print("market_knowledge selftest OK", json.dumps(stats(), ensure_ascii=False))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--query", default="")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--families", default="")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.query:
        try:
            q = json.loads(a.query)
            assert isinstance(q, dict)
        except (ValueError, AssertionError):
            print(json.dumps({"ok": False, "error": "--query 需 JSON object"}, ensure_ascii=False))
            return 2
        fams = tuple(x.strip() for x in a.families.split(",") if x.strip()) or None
        print(json.dumps({"query": q, "rules": match(q, a.top, fams)}, ensure_ascii=False, indent=1))
        return 0
    if a.stats:
        print(json.dumps(stats(), ensure_ascii=False, indent=1))
        return 0
    out, st = build()
    print(json.dumps({"out": str(out.relative_to(ROOT)), "stats": st}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
