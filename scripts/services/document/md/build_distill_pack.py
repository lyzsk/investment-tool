# -*- coding: utf-8 -*-
"""build_distill_pack.py — 蒸馏「素材包」(零 token, 10/17 建, TODO A14②; 参照 scripts/services/document/bilibili/build_pack.py 的写 md 素材包)
动机: 蒸馏会话单次读缓存 4~5M(≈80~96 轮工具调用), 大头是模型自己 grep/cat md、翻 rules/profile、找同票历史——全是机械活。
  前移成脚本: 会话先跑本脚本(一次 Bash), 读一份 pack 就能核销+沉淀, 只有 pack 没覆盖的才按索引补读。
内容(信息截止=目标日, 只用 ≤ 目标日的 md):
  ① 当天本人小节全文(md #### 小节)  ② 当日盘面: 收评 + 涨停分析/龙虎榜里与本人同票的行
  ③ 近 5 个交易日本人小节里提到同票的行  ④ 规则: 同票/同名规则全文(按命中数排序, 限长) + 待验证规则索引行(含行号, 供核销挑选)
  ⑤ 画像目录(profile_index.md 的目录表, 压成一行一节)
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/document/md/build_distill_pack.py --skill liuyiqing[,a658,...] --date 2026-10-16[,2026-10-15] [--print]
  skill = tzzb 账本 id(同 skill 名) 或 taoge/qushitiange/lubenyuan
产物: downloads/distill_pack/<yyyy-MM-dd>/<skill>.md(幂等覆盖); stdout 每个 skill 一行 "PACK <skill> <路径> <KB> | 摘要", 末行 JSON:{...}
出口: 0=全部生成(含"当天无小节"的空包) 1=有 skill 失败 2=用法错
自测: --selftest(离线, 用内置样例)
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MD = ROOT / "md"
OUT = ROOT / "downloads" / "distill_pack"
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import mentors  # noqa: E402  10/17 二B-4: 导师登记表(UP 的 md 小节名=name 字段)
UP_HEAD = {m: "#### " + mentors.get(m)["name"] for m in mentors.ids("UP")}
RECENT_N = 5
CAP_RULES, CAP_IDX, CAP_RECENT, CAP_MKT = 15_000, 6_000, 6_000, 6_000   # 字符数(中文≈1 token/字)
NAME_CODE = re.compile(r"([一-龥A-Za-z*]{2,8})\s*[（(](\d{6})[）)]")
RULE_HEAD = re.compile(r"^#{3,4} ([A-Z]{1,2}\d+[a-z]?)\b")


def md_path(d):
    x = dt.date.fromisoformat(d)
    return MD / f"{x.year}S{(x.month - 1) // 3 + 1}" / f"{d}.md"


def _ns(s):
    return re.sub(r"\s+", "", s)


def section(text, head):
    """按标题文字(忽略空白)取小节正文(到下一个同级或更高级标题前); 无=None"""
    level = len(head) - len(head.lstrip("#"))
    want = _ns(head)
    for m in re.finditer(r"^(#{1,6}) (.+?)\s*$", text, re.M):
        if len(m.group(1)) == level and _ns(m.group(0)) == want:
            rest = text[m.end():]
            nxt = re.search(rf"^#{{1,{level}}} ", rest, re.M)
            return rest[:nxt.start()] if nxt else rest
    return None


def head_of(skill):
    if skill in UP_HEAD:
        return UP_HEAD[skill]
    ledger_file = next((p for p in (ROOT / "scripts" / "services" / "mentor" / "tzzb" / "tzzb_ledgers.json",
                                    ROOT / "scripts" / "tzzb" / "tzzb_ledgers.json") if p.exists()), None)
    if not ledger_file:
        return None
    for L in json.loads(ledger_file.read_text(encoding="utf-8")):
        if (L.get("skill") or L["ledger"]) == skill:
            return f"#### {L['name']}"
    return None


def stocks(sec):
    """{code: name}"""
    out = {}
    for name, code in NAME_CODE.findall(sec or ""):
        out.setdefault(code, name.lstrip("*"))
    return out


def hit_lines(text, keys, width=300):
    return [l.strip()[:width] for l in (text or "").splitlines() if l.strip() and any(k in l for k in keys)]


def cap(lines, n):
    out, tot = [], 0
    for l in lines:
        if tot + len(l) > n:
            out.append(f"…(超出 {n // 1000}k 字截断, 其余自己按需读)")
            break
        out.append(l)
        tot += len(l) + 1
    return out


def rule_blocks(rules_text):
    """[(id, 起始行号, 块文本)]"""
    lines = rules_text.splitlines()
    heads = [(i, m.group(1)) for i, l in enumerate(lines) if (m := RULE_HEAD.match(l))]
    out = []
    for k, (i, rid) in enumerate(heads):
        j = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
        out.append((rid, i + 1, "\n".join(lines[i:j]).rstrip()))
    return out


def idx_line(l):
    """rules_index 一行 → 压缩: '- ID 状态 标题 [→Lnnn]'"""
    m = re.search(r"\(rules\.md#L(\d+)\)", l)
    body = re.split(r"｜| → ", l, maxsplit=1)[0].strip()
    return f"{body[:120]}{f' [L{m.group(1)}]' if m else ''}"


def prev_days(d, n):
    days = sorted(p.stem for p in MD.rglob("20??-??-??.md") if p.stem < d)
    return days[-n:]


def common(d):
    """10/17 晚: 同日所有人共用的部分(收评)只生成一份 _common.md, 会话开头读一次, 不在每人的包里重复"""
    mdf = md_path(d)
    text = mdf.read_text(encoding="utf-8") if mdf.exists() else ""
    L = [f"# 蒸馏公共包 · {d}(所有导师共用, 会话开头读一次)", "", "## 收评", "", ((section(text, "## 收评") or "(无)").strip())[:3000], ""]
    out = OUT / d / "_common.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L), encoding="utf-8")
    return out


def _idx_pcts(mc):
    names = {"sh000001": "上证", "sz399001": "深成", "sz399006": "创业板", "sz399303": "国证2000",
             "sh000688": "科创50", "sh000300": "沪深300", "sh000852": "中证1000"}
    a = " / ".join(f"{names.get(k, k)} {(v.get('pct') if v.get('pct') is not None else '-')}%"
                   for k, v in (mc.get("a_share") or {}).items())
    asia = " / ".join(f"{v.get('name') or k} {(v.get('pct') if v.get('pct') is not None else '-')}%"
                      for k, v in (mc.get("asia") or {}).items())
    fut = " / ".join(f"{v.get('name') or k} {(v.get('pct') if v.get('pct') is not None else '-')}%"
                     for k, v in (mc.get("futures") or {}).items())
    return a, asia, fut


def market_knowledge_section(sec, st, d):
    """market-skill 统一语义层：给蒸馏会话一份相关 M/KD/KS/U 摘要（只作核销/沉淀引用）。"""
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import market_knowledge as MK
        themes = ""
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "paperline" / "tools"))
            import theme_life as TL
            themes = " ".join((TL.top(d, after=True, n=6) or {}).get("近 5 日最活跃题材") or [])
        except Exception:  # noqa: BLE001
            pass
        ctx = {"text": (sec or "") + " " + themes, "theme": themes,
               "timing": "盘后蒸馏", "pattern": "", "purpose": "distill"}
        rows = MK.match(ctx, top=5)
        if not rows:
            return ["## ⑨ market-skill 相关统计（统一语义层）", "", "- 当前情境没命中 M/KD/KS/U；不要硬套。", ""]
        L = ["## ⑨ market-skill 相关统计（统一语义层；只作核销/沉淀引用，不要求每条都用到）", ""]
        L += MK.brief(ctx, top=5)
        return L
    except Exception as e:  # noqa: BLE001
        return ["## ⑨ market-skill 相关统计（统一语义层）", "", f"- 读取失败：{e!r}", ""]


def kline_similar_section(st, d):
    """K 线相似/族统计：shape_lib（族）+ 当日 signal 预计算（同票历史窗口）。"""
    if not st:
        return []
    L = ["## ⑩ K 线相似/族统计（shape_lib + signal 预计算；as-of 见各条）", ""]
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "kline" / "internal"))
        import shape_lib as SL
        for code in list(st)[:6]:
            r = SL.query(code, d)
            if not r:
                L.append(f"- {st[code]}({code})：族库里没有 ≤{d} 的样本")
                continue
            g = r.get("全期") or {}
            L.append(f"- {st[code]}({code})：族 {r.get('fam')}（asof {r.get('asof')} exact={r.get('exact')}）"
                     f" n={g.get('n')}；次日收 P25/中/P75={g.get('次日收 P25/中/P75')}；"
                     f"次日最高 P25/中/P75={g.get('次日最高 P25/中/P75')}")
    except Exception as e:  # noqa: BLE001
        L.append(f"- shape_lib 读取失败：{e!r}")
    try:
        files = sorted((ROOT / "results" / "_live").glob(f"kline_similar_{d}_*.json"))
        if not files:
            L.append("- 当日没有 signal 级 K 线相似预计算（盘中 10:00/10:30/11:30/14:00 才生成）")
        for f in files[-4:]:
            try:
                j = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for code in list(st)[:6]:
                x = (j.get("codes") or {}).get(str(code)) or {}
                hi = (x.get("之后最高") or {})
                if hi.get("中位") is not None:
                    L.append(f"- {st[code]}({code}) @{j.get('at')}：相似段 n={x.get('样本')}，"
                             f"之后最高中位 {hi.get('中位'):+.2f}%（P25 {hi.get('P25'):+.2f} / P75 {hi.get('P75'):+.2f}），"
                             f"到收盘中位 {(x.get('到收盘') or {}).get('中位')}%")
    except Exception as e:  # noqa: BLE001
        L.append(f"- signal 级 K 线相似读取失败：{e!r}")
    L.append("")
    return L


def situation_section(skill, d, cap=24000):
    """该导师目标日真实成交/观点对应的 as-of 情境卡；distill 写规则时必须引用它。"""
    f = ROOT / "skills" / f"{skill}-skill" / "persona" / "samples.jsonl"
    if not f.exists():
        return ""
    rows = []
    try:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get("date")) == d:
                rows.append(r)
    except OSError:
        return ""
    if not rows:
        return ""
    L = ["## ⑧ 情境样本卡（as-of first_t；真实腿/观点专用，和 chain 时点无关）", "",
         "每条卡的 situation 只含当时已发生的数据；outcome 是后来结果，只能核销，不能当情境引用。", ""]
    used = 0
    for r in sorted(rows, key=lambda x: (str(x.get("first_t") or ""), str(x.get("code") or "")))[:30]:
        sit = r.get("situation") or {}
        if not sit:
            L.append(f"- {r.get('date')} {r.get('code')} {r.get('side')} {r.get('first_t')}：无 situation（legacy，不做盘中规则）")
            continue
        q = sit.get("quality")
        L.append(f"### {r.get('date')} {r.get('code')} {r.get('side')} {r.get('first_t')}｜{q}｜{sit.get('as_of')}")
        st = sit.get("stock_context") or {}
        L.append(f"- 个股：成交 {sit.get('exec_px')} / 首腿 {sit.get('first_leg_px')} / 现价 {st.get('px')} / 均价 {st.get('vwap')} / "
                 f"日内高低 {st.get('day_high_so_far')}~{st.get('day_low_so_far')} / 位置 {st.get('pos')}")
        mc = sit.get("market_context") or {}
        a, asia, fut = _idx_pcts(mc)
        L.append(f"- A股({mc.get('t')})：{a or '-'}")
        L.append(f"- 亚洲/期货：{asia or '-'}；{fut or '-'}")
        ov = ((mc.get("overnight") or {}).get("data") or {})
        if ov:
            L.append(f"- 隔夜：{json.dumps(ov, ensure_ascii=False)[:500]}")
        L.append(f"- 情绪：{json.dumps(sit.get('mood') or {}, ensure_ascii=False)}；题材：{json.dumps(sit.get('themes') or {}, ensure_ascii=False)[:500]}")
        L.append(f"- 信号：{json.dumps(sit.get('signals') or [], ensure_ascii=False)[:500]}")
        out = r.get("outcome") or {}
        L.append(f"- [结果，不是情境] 当日 {json.dumps(out.get('day') or {}, ensure_ascii=False)}；次日 {json.dumps((out.get('next') or {}), ensure_ascii=False)[:300]}")
        L.append("")
        used += len("\n".join(L[-7:]))
        if used > cap:
            L.append(f"(情境卡超 {cap // 1000}k 字，余下 {len(rows) - len([x for x in L if x.startswith('### ')])} 条未展开)")
            break
    return "\n".join(L)


def build(skill, d):
    head = head_of(skill)
    if not head:
        raise ValueError(f"未知 skill/账本: {skill}")
    pdir = ROOT / "skills" / f"{skill}-skill" / "persona"
    mdf = md_path(d)
    text = mdf.read_text(encoding="utf-8") if mdf.exists() else ""
    sec = section(text, head)
    st = stocks(sec)
    keys = list(st) + [n for n in st.values() if len(n) >= 2]
    L = [f"# 蒸馏素材包 · {skill} · {d}", "",
         f"> 零 token 机械生成(scripts/services/document/md/build_distill_pack.py, {dt.datetime.now():%m-%d %H:%M}); 信息截止={d}。数字/原文照抄, 不要重算; 包里没有的才去读原件。",
         f"> 同票: {', '.join(f'{n}({c})' for c, n in st.items()) or '无(当日小节无 名称(代码) 形式的标的)'}", ""]
    L += [f"## ① 当天本人小节 `{head}`({mdf.relative_to(ROOT).as_posix()})", ""]
    L += [sec.strip() if sec and sec.strip() else "(当天无此小节或小节为空 = 无可沉淀/空仓日, 照工作流按正常结果处理)", ""]
    # ② 盘面
    # 10/17 晚: 收评人人相同 → 挪进同日公共包 _common.md(会话里只读一次), 这里只放本人同票行
    mk = ["## ② 当日盘面(同一 md; 收评等公共部分见同目录 _common.md, 会话开头读一次即可)", ""]
    if keys:
        zt = hit_lines(section(text, "## 涨停分析") or "", keys)
        lhb = []
        sec_l = section(text, "### 龙虎榜") or ""
        for c in st:
            m = re.search(rf"^#### [^\n]*{c}\s*$([\s\S]*?)(?=^#### |\Z)", sec_l, re.M)
            if m:
                lhb.append(f"- 龙虎榜 {st[c]}({c}): " + " / ".join(x.strip() for x in m.group(1).splitlines() if x.strip())[:600])
        mk += ["### 涨停分析里的同票行", ""] + (zt or ["(无)"]) + ["", "### 龙虎榜同票", ""] + (lhb or ["(无)"]) + [""]
    L += cap(mk, CAP_MKT + 3000)
    # ③ 近 5 天同票
    L += [f"## ③ 近 {RECENT_N} 个交易日本人小节里的同票记录", ""]
    rec = []
    if keys:
        for pd in prev_days(d, RECENT_N):
            s2 = section(md_path(pd).read_text(encoding="utf-8"), head) if md_path(pd).exists() else None
            hl = hit_lines(s2, keys)
            if hl:
                rec += [f"**{pd}**"] + [f"- {x.lstrip('- ')}" for x in hl]
    L += cap(rec, CAP_RECENT) if rec else ["(无)"]
    L.append("")
    # ④ 规则
    rf = pdir / "rules.md"
    blocks = rule_blocks(rf.read_text(encoding="utf-8")) if rf.exists() else []
    scored = sorted(((sum(b.count(k) for k in keys), rid, ln, b) for rid, ln, b in blocks if keys), key=lambda x: -x[0])
    same = [x for x in scored if x[0] > 0]
    L += [f"## ④ 规则(源 {rf.relative_to(ROOT).as_posix()}, 共 {len(blocks)} 条)", "", f"### 同票/同名规则全文({len(same)} 条, 按命中数排序)", ""]
    body, tot, shown = [], 0, 0
    for n, rid, ln, b in same:
        if len(b) > 3000:   # 单条规则验证记录很长(桃哥单条可达 1 万字+): 只给前 3000 字, 余下按行号补读
            b = b[:3000] + f"\n…(本条余下 {len(b) - 3000} 字未展开, rules.md 第 {ln} 行起)"
        if tot + len(b) > CAP_RULES and shown:
            body.append(f"…其余 {len(same) - shown} 条超 {CAP_RULES // 1000}k 字未展开(按行号补读): " + ", ".join(f"{x[1]}(L{x[2]})" for x in same[shown:][:40]))
            break
        body += [f"<!-- R {rid} rules.md 第 {ln} 行起, 命中 {n} -->", b[:CAP_RULES], ""]
        tot += len(b)
        shown += 1
    L += body or ["(无)", ""]
    ri = pdir / "rules_index.md"
    if ri.exists():
        pend = [idx_line(l) for l in ri.read_text(encoding="utf-8").splitlines() if l.startswith("- ") and "⏳" in l]
        L += ["", f"### 待验证规则索引({len(pend)} 条; 核销时按 [L行号] 只读需要的那几条)", ""] + cap(pend, CAP_IDX)
    else:
        L += ["", "### 待验证规则索引", "", "(rules_index.md 缺失: 按工作流 grep rules.md 的 [待验证])"]
    # ⑤ 画像目录
    pi = pdir / "profile_index.md"
    L += ["", f"## ⑤ 画像目录(源 {pi.relative_to(ROOT).as_posix()}; 改画像时按行号只读对应节)", ""]
    if pi.exists():
        for l in pi.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\| (S\d+) \| ([^|]+) \| ([^|]*) \| (L[\d-]+) \|", l)
            if m:
                L.append(f"- {m.group(1)} {m.group(2).strip()[:40]} {m.group(4)}｜{m.group(3).strip()[:60]}")
    else:
        L.append("(profile_index.md 缺失)")
    L.append("")
    # ⑥ 公共情境与跨skill证据：统一从知识底座取，不让每个模块另拼一套
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))
        from context_pack import knowledge_section
        from store import KnowledgeStore
        store = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
        for code in st:
            extra = knowledge_section(store, code, f"{d}T23:59:59")
            if extra:
                L += ["", extra, ""]
        store.close()
    except Exception:
        pass
    # ⑦ 案例检索（复用 ontology.case_retrieval：情境格 + 拓扑 + 正负样本 + 防偷看）
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "core"))
        import case_retrieval as CR
        L += ["", "## ⑦ 同情境历史案例（只取查询日前的本体与行情）", ""]
        for code in list(st)[:3]:
            q = CR.query_situation(code, d, side="买")
            R = CR.retrieve(q)
            L += [CR.render(R)[:1800], ""]
    except Exception as e:   # noqa: BLE001
        L += ["", f"## ⑦ 同情境历史案例（检索失败：{e!r}）", ""]
    # ⑨ market-skill 统一语义层 + ⑩ K 线相似（只读，供核销/沉淀引用）
    L += [""] + market_knowledge_section(sec or "", st, d) + [""] + kline_similar_section(st, d)
    # ⑪ paper 链 vs 本人 偏离
    try:
        fpt = (ROOT / "skills" / f"{skill}-skill" / "persona" / "fingerprint.md").read_text(encoding="utf-8")
        m = re.search(r"<!-- AUTO:paper偏离 -->([\s\S]*?)<!-- /AUTO:paper偏离 -->", fpt)
        if m:
            L += ["## ⑦ paper 链 vs 本人 偏离(看'看见没选'和'仓位差'两类: 这是规则 / 画像要改进的地方; '看不见'是候选池问题, 不要为它改规则)", "", m.group(1).strip(), ""]
    except OSError:
        pass
    sit = situation_section(skill, d)
    if sit:
        L += ["", sit, ""]
    out = OUT / d / f"{skill}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L), encoding="utf-8")
    return out, {"stocks": len(st), "sec": bool(sec and sec.strip()), "same_rules": len(same), "recent_lines": len([x for x in rec if x.startswith("- ")])}


def selftest():
    t = "# d\n## 收评\n沪指涨\n## 涨停分析\n- 百洋股份 涨停 医药\n- 别的 涨停\n## 复盘\n### bilibili\n#### 刘 忆青\n\n- 百洋股份(002696): 14:56 卖\n【推测】\n- 跌停走\n#### A658\nx\n"
    s = section(t, "#### 刘忆青")
    assert s and "002696" in s and "A658" not in s, s
    assert stocks(s) == {"002696": "百洋股份"}
    rb = rule_blocks("# x\n### R1 甲\na\n### R2 乙 百洋股份\nb\n## 修订\n#### R3 丙\nc\n")
    assert [r[0] for r in rb] == ["R1", "R2", "R3"] and rb[1][1] == 4 and "百洋" in rb[1][2]
    assert idx_line("- R6 ⏳ 标题｜后面 → 规则: x [→正文](rules.md#L25)") == "- R6 ⏳ 标题 [L25]"
    assert hit_lines(section(t, "## 涨停分析"), ["百洋股份"]) == ["- 百洋股份 涨停 医药"]
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill")
    ap.add_argument("--date")
    ap.add_argument("--print", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not a.skill or not a.date:
        print("用法: --skill <x>[,<y>] --date yyyy-MM-dd[,yyyy-MM-dd]")
        return 2
    res, fail = {}, []
    for d in [x.strip() for x in a.date.split(",") if x.strip()]:
        common(d)
        for sk in [x.strip() for x in a.skill.split(",") if x.strip()]:
            key = f"{sk}@{d}"
            try:
                p, info = build(sk, d)
                kb = p.stat().st_size / 1024
                res[key] = p.relative_to(ROOT).as_posix()
                print(f"PACK {sk} {res[key]} {kb:.1f}KB | 同票 {info['stocks']} / 同票规则 {info['same_rules']} / 近{RECENT_N}天同票行 {info['recent_lines']}"
                      + ("" if info["sec"] else " / 当天无小节"))
                if a.print:
                    print(p.read_text(encoding="utf-8"))
            except Exception as e:   # noqa: BLE001
                fail.append(key)
                print(f"PACK_FAIL {key}: {type(e).__name__}: {e}")
    print("JSON:" + json.dumps({"date": a.date, "packs": res, "fail": fail}, ensure_ascii=False))
    return 1 if fail else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
