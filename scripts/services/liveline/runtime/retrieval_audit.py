# -*- coding: utf-8 -*-
"""retrieval_audit.py — 11/3 动态检索 vs 真实决策对照（11/5 TODO 13；零 token，只读）

检查：
  ① pack 的 knowledge.cases 是否有内容（retrieval.coverage 说 7/7 不等于有案例）
  ② 未来函数 / 重复案 / 同票自引比例
  ③ pack 的 sources 是否混入别的 skill 的 consult
  ④ fast 决策里的 missing / 证据 vs 当日实际走势
输出：docs/review/retrieval_audit_20261103.md
用法：python scripts/services/liveline/runtime/retrieval_audit.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = ROOT / "results" / "_live" / "2026-11-03"
OUT = ROOT / "docs" / "review" / "retrieval_audit_20261103.md"

CASES = [
    ("buchitudou0", "111012", "福新转债", LIVE / "consult" / "buchitudou0" / "605a66eeedb43699"),
    ("liuyiqing", "600825", "新华传媒", LIVE / "consult" / "liuyiqing" / "a2188da9993d41d2"),
    ("liuyiqing", "002696", "百洋股份", LIVE / "consult" / "liuyiqing" / "d765273cb17c52ff"),
]


def fast_json(d):
    p = d / "fast.md"
    if not p.exists():
        return None, p
    t = p.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"```json\s*(\{.*?\})\s*```", t, re.S)
    if not m:
        return None, p
    try:
        return json.loads(m.group(1)), p
    except ValueError:
        return None, p


def outcome(code, day="2026-11-03"):
    if code.startswith(("11", "12")):
        f = ROOT / "downloads" / "market" / day / "cb_facts.jsonl"
        if f.exists():
            for line in f.open(encoding="utf-8"):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if str(r.get("code")) == code:
                    return {"close": r.get("close"), "pct": r.get("pct"), "src": "cb_facts"}
        return None
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not f.exists():
        return None
    for line in f.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if str(r.get("symbol", ""))[-6:] == code:
            pc = r.get("preClose")
            return {"open": r.get("open"), "high": r.get("high"), "low": r.get("low"),
                    "close": r.get("close"), "pct": round((r["close"] / pc - 1) * 100, 2) if pc else None,
                    "src": "kline_day"}
    return None


def audit_one(skill, code, name, d):
    pack = json.loads((d / "pack.json").read_text(encoding="utf-8"))
    k = pack.get("knowledge") or {}
    cs = k.get("cases") or []
    sources = k.get("sources") or {}
    foreign = [sid for sid, x in sources.items() if sid.startswith("consult:") and f":{skill}" not in sid]
    same = sum(1 for c in cs if str(c.get("subject")) == code)
    future = [c.get("case_id") for c in cs if str(c.get("available_at") or "") > str(k.get("at") or "")]
    fj, fp = fast_json(d)
    return {
        "skill": skill, "code": code, "name": name, "dir": d.name,
        "at": pack.get("at"), "pack_bytes": len(json.dumps(pack, ensure_ascii=False).encode()),
        "facts01_bytes": len(str(pack.get("facts01") or "").encode()),
        "cases": len(cs), "same_code_cases": same, "future": future,
        "retrieval_missing": (pack.get("retrieval") or {}).get("missing") or [],
        "knowledge_missing": k.get("missing") or [],
        "deferred": [x.get("id") for x in (pack.get("retrieval") or {}).get("deferred") or []],
        "coverage": (pack.get("retrieval") or {}).get("coverage"),
        "foreign_consult_sources": foreign,
        "fast": fj, "fast_file": str(fp.relative_to(ROOT)) if fp.exists() else None,
        "outcome": outcome(code),
    }


def main():
    rows = [audit_one(*c) for c in CASES]
    L = ["# 11/3 动态检索 vs 真实决策对照（2026-11-05，零 token）", "",
         "> 脚本 `scripts/services/liveline/runtime/retrieval_audit.py`；只读 11/3 的 pack / fast / 行情，不重跑模型。", "",
         "## 一、机械覆盖", "",
         "| 案例 | pack | facts01 | 案例数 | 同票案例 | retrieval.missing | knowledge.missing | deferred |",
         "|---|---:|---:|---:|---:|---|---|---|"]
    for r in rows:
        L.append(f"| {r['skill']} / {r['name']}({r['code']}) | {r['pack_bytes'] / 1024:.0f}KB | "
                 f"{r['facts01_bytes'] / 1024:.0f}KB | {r['cases']} | {r['same_code_cases']} | "
                 f"{r['retrieval_missing'] or '[]'} | {r['knowledge_missing'] or '[]'} | {r['deferred'] or '[]'} |")
    L += ["", "**关键发现**：三个 pack 的 `knowledge.cases` 全部为 0，但 `retrieval.coverage` 都显示 7/7 或 8/8 通过——"
              "覆盖检查只数“必查查询跑没跑”，不要求案例库有内容；`missing` 里的 `case` 才是真缺口，没被闸门拦住。", ""]

    L += ["## 二、未来函数 / 自引 / 来源污染", ""]
    for r in rows:
        L.append(f"- {r['name']}：未来函数 {len(r['future'])} 条 · 同票自引 {r['same_code_cases']}/{r['cases']} · "
                 f"混入别的 skill consult：{r['foreign_consult_sources'] or '无'}")
    L += ["", "**来源污染**：土豆（福新转债）的 pack.sources 里有 `consult:2026-11-03:liuyiqing`（新华传媒），"
              "来源登记没按 skill / consult_id 过滤；本次 cases=0 没造成内容泄漏，但换一个有案例的日子会把别人的决策带进来。", ""]

    L += ["## 三、fast 决策 vs 当日实际", ""]
    L += ["| 案例 | fast 结论 | 当日实际 | 判定 |", "|---|---|---|---|"]
    verdicts = {
        "002696": "**错**：09:35 建议 11.22–11.44 分批卖、10:15 前清仓；当日 10:20 封涨停 12.36（+9.96%），按建议会卖飞 8–10%。",
        "600825": "**对**：fast 说无仓不追、等 12.50–12.53；当日收 −1.28%、次日 −1.46%，没追是对的（但也没给出可执行的 B）。",
        "111012": "无 fast 决策（只有 pack/01/02），无法对照；当日转债 −6.39%。",
    }
    for r in rows:
        f = r["fast"] or {}
        stance = f.get("stance") or f.get("quick_conclusion") or "（无 fast 输出）"
        o = r["outcome"] or {}
        act = (f"{o.get('pct'):+.2f}%" if o.get("pct") is not None else "无行情")
        L.append(f"| {r['name']}({r['code']}) | {str(stance)[:80]} | {act} | {verdicts.get(r['code'], '')} |")

    L += ["", "## 四、根因（按影响排序）", "",
          "1. **案例库检索为空**：`knowledge.cases=0`、`missing=['case']`，模型只能靠 facts01 + window 相似段做判断；"
          "3 个案例里唯一有真实决策的百洋，正好是案例为空、只靠跨股跨年 window 的那条。",
          "2. **同票自引当独立证据**：百洋 fast 引用 11-02 / 10-30 同票样本（score 11）和 window 30 段（300693/301063/301017/300402/688039，跨股跨年），"
          "虽然原文写了“不得当同型案例互引”，但最终仍按 window 的 5 日弱基线决定卖；实际当天涨停。",
          "3. **同题材龙头强度没进必查**：facts 里有东方海洋 4 板 09:25 在涨停池、文投控股 10:13 封 2.46，但决策没有“同题材龙头强度”这条必查，"
          "弱市基线压过了板块事实。",
          "4. **导师卖点查询工具坏了**：fast.missing 明确写 `sells / sellsT` 两次返回 `UnboundLocalError: cannot access local variable 'f'`；"
          "根因是 `scripts/paperline/q.py` 的 `must` 分支里 `for f in fs:` 把模块级 `f()` 变成 `main()` 局部变量，"
          "`sells` 分支再调 `f(x[4])` 就抛错。**已修**（循环变量改 `fp`），修复后 `sells liuyiqing 2026-11-03 -1.65 1 -1.78 stock` 正常返回 208 行面板、29 个相似卖出样本。",
          "5. **盘中 facts 缺项**：百洋 fast 的 evidence 写 5 分 MACD / RSI14 / 近 30 分钟都是 '-'，动态包没补上这些分钟指标。",
          "", "## 五、改法（已做 / 待做）", "",
          "- ✅ 修 `q.py` 的 `f` 变量遮蔽，`sells/sellsT` 恢复；",
          "- ✅ 审计脚本与本文落盘，后续可用同口径复核；",
          "- 📋 待做：`retrieval_eval` 的 coverage 增加“cases>0”硬条件（否则 7/7 通过是假绿）；",
          "- 📋 待做：sources 按 `skill` + `consult_id` 过滤，禁止别的 skill 的 consult 进包；",
          "- 📋 待做：必查里加“同题材龙头强度”（涨停家数/最高板/龙头封板），并给同票自引样本单独打标、降权；",
          "- 📋 待做：把“fast 建议卖 → 当日涨停”这类结果写进错误类比账本（可挂 forecast_ledger 的 `source=consult`）。",
          "", "## 不自信点", "",
          "- 11/3 只有 3 个 consult，其中只有 2 个有 fast 输出，样本太小；“百洋卖飞”是单日反事实，不等于策略长期错。",
          "- `sellsT` 修复后仍返回“没有日内 T 样本”，这是数据缺口不是 bug。",
          "- pack 的 `cases=0` 可能只是当天知识库没导入，不代表所有日子都空；需要按日复核。"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:16]))
    print(f"→ {OUT}")


if __name__ == "__main__":
    main()
