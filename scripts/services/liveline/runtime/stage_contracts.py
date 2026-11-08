# -*- coding: utf-8 -*-
"""分阶段输出契约（2026-11-03 重做）

为什么不是一套 decision schema 管到底：
- fast / slow06 才是“决策”：stance/action/orders；
- slow03 是“多空辩论 + skill 适用性”：bull/bear/verdict，没有买卖动作；
- slow04 是“候选池”：main/backup/candidates，没有单一 stance；
- 02 是确定性事实包，不经过模型。

数据底座仍然保留：每一步归一化后都落 case_record（03=辩论、04=候选、06=决策），
但**缺字段只报 missing、不补 "null"**。模型先归一化，再按本阶段 schema 校验。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import claude_call as CC  # noqa: E402

WIRE_SCHEMA = {"type": "object"}   # 只要求模型返回 JSON 对象；业务契约在下面

CONFIDENCE = {
    "type": "object",
    "required": ["raw"],
    "properties": {
        "raw": {"type": "string", "minLength": 1},
        "n": {"type": "integer"},
        "reason": {"type": "string"},
    },
}

DECISION_SCHEMA = {
    "type": "object",
    "required": ["stance", "action", "evidence", "confidence", "invalid_if", "next_check"],
    "properties": {
        "stance": {"type": "string", "minLength": 1},
        "action": {"type": "string", "minLength": 1},
        "evidence": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "confidence": CONFIDENCE,
        "invalid_if": {"type": "string", "minLength": 1},
        "next_check": {"type": "string", "minLength": 1},
        # 11/7 P1：失效条件的机械可判版本；thread_watch 用它盯盘，invalid_if 仍是人话全文。
        "invalid_if_rules": {"type": "array", "items": {"type": "object", "required": ["kind"], "properties": {
            "kind": {"type": "string", "enum": ["price_below", "price_above", "pct_from_high", "pct_from_decision",
                                                "vwap_break", "signal", "time", "market_zt_below", "market_zt_above"]},
            "value": {}, "ref": {"type": "string"}, "note": {"type": "string"}}}},
        "choices": {"type": "array", "maxItems": 3},
        "rules": {"type": "array"},
        "changes": {"type": "array"},
        "missing": {"type": "array", "items": {"type": "string"}},
        # 11/3: 条件单/市价单是合法输出(price="市价"/"动态...", qty="剩余")，
        # 不能按限价单 schema 判死；执行层再把可执行限价单与条件单分开。
        "orders": {"type": "array", "items": {
            "type": "object",
            "required": ["side"],
            "properties": {
                "side": {"type": "string", "enum": ["BUY", "SELL"]},
                "price": {},
                "qty": {},
                "t": {"type": "string"},
                "op": {"type": "string"},
                "type": {"type": "string"},
                "trigger": {"type": "string"},
                "note": {"type": "string"},
                "why": {"type": "string"},
                "code": {"type": "string"},
            },
        }},
    },
}

DEBATE_SCHEMA = {
    "type": "object",
    "required": ["bull", "bear", "evidence", "skill_fit", "verdict", "confidence", "invalid_if"],
    "properties": {
        "bull": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "bear": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "evidence": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "skill_fit": {"type": "string", "minLength": 1},
        "verdict": {"type": "string", "minLength": 1},
        "confidence": CONFIDENCE,
        "invalid_if": {"type": "string", "minLength": 1},
        "next_check": {"type": "string"},
        "counterexamples": {"type": "array", "items": {"type": "string"}},
        "missing": {"type": "array", "items": {"type": "string"}},
    },
}

CANDIDATE = {
    "type": "object",
    "required": ["code", "direction", "trigger", "evidence", "confidence", "invalid_if"],
    "properties": {
        "code": {"type": "string", "minLength": 1},
        "name": {"type": "string"},
        "direction": {"type": "string", "minLength": 1},
        "trigger": {"type": "string", "minLength": 1},
        "evidence": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "confidence": CONFIDENCE,
        "invalid_if": {"type": "string", "minLength": 1},
        "why": {"type": "string"},
    },
}

CANDIDATES_SCHEMA = {
    "type": "object",
    "required": ["main", "candidates", "confidence", "invalid_if"],
    "properties": {
        "main": CANDIDATE,
        "backup": {"type": "array", "items": CANDIDATE},
        "candidates": {"type": "array", "minItems": 1, "maxItems": 5, "items": CANDIDATE},
        "market_view": {"type": "string"},
        "confidence": CONFIDENCE,
        "invalid_if": {"type": "string", "minLength": 1},
        "missing": {"type": "array", "items": {"type": "string"}},
    },
}

CONTRACTS = {
    "base": {"kind": "base", "schema": WIRE_SCHEMA},
    "fast": {"kind": "decision", "schema": DECISION_SCHEMA},
    "slow06": {"kind": "decision", "schema": DECISION_SCHEMA},
    "slow03": {"kind": "debate", "schema": DEBATE_SCHEMA},
    "slow04": {"kind": "candidates", "schema": CANDIDATES_SCHEMA},
}

# 兼容旧导入（有代码只认这些名字）；新代码请按阶段取 CONTRACTS
SCHEMA = DECISION_SCHEMA
SLOW03_SCHEMA = DEBATE_SCHEMA

TYPE_RULES = """【JSON 类型硬约束（违反=本步作废；程序只读机器类型，不读自然语言）】
- confidence 必须是对象：{"raw": 字符串(必填), "n": 整数(可省略), "reason": 字符串}。
  n 只能写单个整数（如 9）；禁止写 "R39 n=9"、"6~9"、"样本不足" 这类文字。
  不是单个整数就省略 n，把说明放进 reason。
- evidence / bull / bear / counterexamples 必须是字符串数组；不要给对象或数字。
- orders 必须是数组；每张单 side 只能是 BUY 或 SELL，price 数字，qty 整数，code 字符串。
- stance / action / invalid_if / next_check / verdict / skill_fit 必须是字符串；不要给对象或数组。
- 缺数据写进 missing 或用文字说明；不要用 null / 空字符串占位。
"""

PROMPTS = {
    "fast": """只输出一个 JSON 对象，字段：
  stance(一句话方向) / action(具体观察或动作) / evidence(非空字符串数组) /
  confidence {raw:字符串, n:整数或省略, reason:字符串} / invalid_if / next_check；可选 choices/rules/orders。
  confidence.n 只能写单个整数；不要写 "n=9"、"6~9" 或解释文字。
另给 invalid_if_rules（2~5 条可机械判的失效条件）：kind 只能是 price_below / price_above /
  pct_from_high / pct_from_decision / vwap_break / signal / time / market_zt_below / market_zt_above；
  price_* 的 value=价格，pct_* 的 value=百分比(如 2.93)，signal 的 value=信号类型(如 S7)，time 的 value=HH:MM。
  invalid_if 仍写人话全文；invalid_if_rules 是给机械盯盘用的版本。
不要编造：材料里没有的证据写进 missing，不要补 "null" 或空话。""",
    "slow03": """只输出一个 JSON 对象（辩论，不是买卖决策），字段：
  bull(非空字符串数组，最强多方) / bear(非空字符串数组，最强空方) /
  evidence(非空字符串数组，引用 01/02/03 材料) / skill_fit(该 skill 在此情境适用性) /
  verdict(多/空/平/不确定) / confidence {raw:字符串, n:整数或省略, reason:字符串} / invalid_if /
  counterexamples(可选) / next_check(可选) / missing(可选)。
  confidence.n 只能写单个整数；不要写 "R39 n=9"、"6~9" 或解释文字，解释放 reason。
不要输出 stance/action/orders；不要替 04 选题，不要编造材料里没有的证据。""",
    "slow04": """只输出一个 JSON 对象（候选池，不是买卖决策）。
【硬约束】每个候选(main/candidates/backup)必须包含全部 6 字段: code/direction/trigger/evidence/confidence/invalid_if, 缺一不可; 缺任何一个字段 = 本次输出无效。
照这个结构写全(每个字段都要有实质内容, 不写 "null"/空字符串):
{
  "main": {"code":"002708","name":"光洋股份","direction":"空(弱势延续)","trigger":"失守17.36-17.22则弱势确认","evidence":["题材退潮","跌破近5日低点17.80"],"confidence":{"raw":"中","reason":"..."},"invalid_if":"放量收复17.80"},
  "candidates": [{"code":"...","direction":"...","trigger":"...","evidence":["..."],"confidence":{"raw":"..."},"invalid_if":"..."}],
  "confidence": {"raw":"中"}, "invalid_if":"...", "missing": []
}
最多 3 个方向；没有把握的方向写进 missing，不要硬凑个股；不要输出 stance/action/orders。""",
    "slow06": """只输出一个 JSON 对象（操作决策）。
【硬约束】stance/action/evidence/confidence/invalid_if/next_check 全部必填, evidence 至少 1 条; 缺任何一个 = 本次输出无效。
照这个结构写全:
{
  "stance":"偏空防守","action":"不新增买单, 跌破17.22且5分钟收不回则离场","evidence":["题材退潮","低于均价线"],
  "confidence":{"raw":"中","reason":"..."},"invalid_if":"放量收复均价线","next_check":"次日竞价强度",
  "invalid_if_rules":[{"kind":"price_above","value":20.69,"note":"收复昨收"},{"kind":"vwap_break","note":"跌破均价线"},{"kind":"time","value":"10:30"}],
  "orders":[{"side":"SELL","price":17.22,"qty":600,"code":"002708","why":"止损"}]
}
需要操作时给 orders(side 只用 BUY 或 SELL，每张单必须写 code)；05 会机械做 G1~G7，不自动成交。不要编造账户、价格或数量；缺数据写 missing。""",
}


def prompt_block(stage):
    return ("\n\n【本阶段输出契约】\n" + TYPE_RULES + "\n" + PROMPTS.get(stage, PROMPTS["fast"])
            + "\npack 只含决策必需的聚合证据；缺的逐条历史/窗口/分时用 ./q 按需查，不要把全量原始数据要求塞进包。")


def _text(v):
    if isinstance(v, str):
        return v.strip() or None
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, dict):
        # 常见模型会写 {"overall": "部分适用", ...} / {"verdict": "..."} / {"thesis": "..."}
        for k in ("overall", "verdict", "thesis", "claim", "text", "summary", "note"):
            if isinstance(v.get(k), str) and v[k].strip():
                return v[k].strip()
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return json.dumps(v, ensure_ascii=False)
    return None


def _list(v):
    if v is None:
        return None
    if isinstance(v, list):
        out = []
        for x in v:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                head = str(x.get("claim") or x.get("thesis") or x.get("text") or "").strip()
                ev = _list(x.get("evidence") or x.get("证据"))
                out.append((head + ("；证据：" + "；".join(ev) if ev else "")) if head else json.dumps(x, ensure_ascii=False))
            else:
                out.append(json.dumps(x, ensure_ascii=False))
        return out
    if isinstance(v, dict):
        head = str(v.get("claim") or v.get("thesis") or v.get("overall") or v.get("verdict") or "").strip()
        ev = _list(v.get("evidence") or v.get("证据"))
        if head or ev:
            return [head + ("；证据：" + "；".join(ev) if ev else "") if head else "；".join(ev or [])]
        return [f"{k}: {x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)}" for k, x in v.items()]
    return [str(v)] if str(v).strip() else None


def _nested_evidence(d):
    """03 常把证据放在 strongest_bull[].evidence / strongest_bear[].evidence / evidence_layers。"""
    out = []
    for key in ("public_verified_evidence", "evidence_layers"):
        out += _list(d.get(key)) or []
    for key in ("strongest_bull", "strongest_bear", "bull", "bear", "candidate_bs", "rules_cited"):
        v = d.get(key)
        for item in (v if isinstance(v, list) else [v]):
            if isinstance(item, dict):
                out += _list(item.get("evidence") or item.get("证据")) or []
    return list(dict.fromkeys(out)) or None


def _conf(v):
    if v is None:
        return None
    if isinstance(v, str):
        return {"raw": v.strip()} if v.strip() else None
    if isinstance(v, dict):
        d = dict(v)
        for k in ("value", "level", "cap", "label"):
            if not d.get("raw") and d.get(k) is not None:
                d["raw"] = str(d[k])
                break
        if not d.get("raw"):
            d["raw"] = "未标"
        # 11/4 治本: 模型常把 raw 写成 float(如 0.68), dict 分支原先只在缺失时补 string,
        # 已有 number 时原样穿过 → 撞 schema 的 string 要求。统一收编成字符串。
        d["raw"] = str(d["raw"])
        # 11/7 治本: confidence.n 契约是 integer/可省略，但模型反复写成 "R39 n=9"/"6~9" 等文字。
        # 不在校验层放水：单个整数就收成 int；不是整数就删掉 n，把原文写进 reason（信息不丢，阶段不废）。
        if "n" in d:
            n = d.get("n")
            if n is None:
                d.pop("n", None)
            elif isinstance(n, bool):
                d.pop("n", None)
                d["reason"] = _append_reason(d.get("reason"), f"n说明: 布尔值 {n} 已忽略")
            elif isinstance(n, int):
                pass
            elif isinstance(n, float) and n.is_integer():
                d["n"] = int(n)
            elif isinstance(n, str) and re.fullmatch(r"\s*\d+\s*", n):
                d["n"] = int(n.strip())
            else:
                d.pop("n", None)
                note = n if isinstance(n, str) else json.dumps(n, ensure_ascii=False)
                d["reason"] = _append_reason(d.get("reason"), f"n说明: {note}")
        return d
    return {"raw": str(v)}


def _append_reason(reason, note):
    reason = str(reason or "").strip()
    note = str(note or "").strip()
    if not note:
        return reason
    return (reason + "；" + note) if reason else note


def _pick(d, *keys):
    for k in keys:
        if d.get(k) not in (None, "", [], {}):
            return d[k]
    return None


def _candidate(v):
    if isinstance(v, str):
        return {"code": v, "direction": "待补", "trigger": "待补", "evidence": ["仅给出代码，缺方向/触发"], "confidence": {"raw": "低"}, "invalid_if": "数据不足"}
    d = dict(v or {})
    out = {
        "code": _text(_pick(d, "code", "symbol", "股票代码")),
        "name": _text(d.get("name")),
        "direction": _text(_pick(d, "direction", "方向", "theme", "板块")),
        "trigger": _text(_pick(d, "trigger", "条件", "entry", "buy_trigger")),
        "evidence": _list(_pick(d, "evidence", "证据", "why")),
        "confidence": _conf(_pick(d, "confidence", "置信度", "conf")),
        "invalid_if": _text(_pick(d, "invalid_if", "失效条件", "invalidation")),
        "why": _text(d.get("why")),
    }
    return {k: v for k, v in out.items() if v is not None}


def _orders(v):
    if not isinstance(v, list):
        return None
    out = []
    for o in v:
        if not isinstance(o, dict):
            continue
        x = dict(o)
        side = str(x.get("side") or x.get("方向") or "").strip()
        x["side"] = {"买入": "BUY", "买": "BUY", "B": "BUY", "卖出": "SELL", "卖": "SELL", "S": "SELL"}.get(side, side.upper())
        if x.get("price") is not None:
            try:
                x["price"] = float(x["price"])
            except (TypeError, ValueError):
                pass
        if x.get("qty") is not None:
            try:
                x["qty"] = int(float(x["qty"]))
            except (TypeError, ValueError):
                pass
        out.append(x)
    return out


def normalize_stage(stage, obj):
    """只修别名/类型；缺什么就让它缺，绝不补内容。"""
    d = dict(obj or {}) if isinstance(obj, dict) else {}
    kind = CONTRACTS.get(stage, CONTRACTS["fast"])["kind"]
    if kind == "base":
        return d
    if kind == "decision":
        out = {
            "stance": _text(_pick(d, "stance", "view", "opinion", "bias", "结论")),
            "action": _text(_pick(d, "action", "suggestion", "plan", "operation", "操作")),
            "evidence": _list(_pick(d, "evidence", "证据", "reasons")) or _nested_evidence(d),
            "confidence": _conf(_pick(d, "confidence", "置信度", "conf")),
            "invalid_if": _text(_pick(d, "invalid_if", "invalidation", "失效条件", "failure_condition")),
            "next_check": _text(_pick(d, "next_check", "next", "next_step", "下一检查点")),
        }
        for k in ("choices", "rules", "changes", "missing"):
            if d.get(k) is not None:
                out[k] = d[k]
        if d.get("orders") is not None:
            out["orders"] = _orders(d["orders"])
    elif kind == "debate":
        ev = _list(_pick(d, "evidence", "证据", "evidence_layers", "public_verified_evidence")) or _nested_evidence(d)
        out = {
            "bull": _list(_pick(d, "bull", "strongest_bull", "bull_case", "多方")),
            "bear": _list(_pick(d, "bear", "strongest_bear", "bear_case", "空方")),
            "evidence": ev,
            "skill_fit": _text(_pick(d, "skill_fit", "applicability", "skill_applicability", "适用性")),
            "verdict": _text(_pick(d, "verdict", "conclusion", "stance", "overall", "结论")),
            "confidence": _conf(_pick(d, "confidence", "置信度", "conf")),
            "invalid_if": _text(_pick(d, "invalid_if", "invalidation", "失效条件", "failure_condition")),
        }
        for k, aliases in (("counterexamples", ("counterexamples", "counterexamples_and_adversarial_review", "counterexamples_and_case_differences")),
                           ("next_check", ("next_check", "next", "next_step")),
                           ("missing", ("missing", "missing_data"))):
            v = _pick(d, *aliases)
            if v is not None:
                out[k] = _text(v) if k == "next_check" else _list(v) if k != "missing" else v

    else:
        main = _candidate(_pick(d, "main", "primary", "首选") or {})
        cands = _pick(d, "candidates", "choices", "options", "候选")
        cands = [_candidate(x) for x in cands] if isinstance(cands, list) else ([main] if main else None)
        out = {
            "main": main or None,
            "candidates": cands,
            "confidence": _conf(_pick(d, "confidence", "置信度", "conf")),
            "invalid_if": _text(_pick(d, "invalid_if", "invalidation", "失效条件")),
        }
        for k in ("backup", "market_view", "missing"):
            if d.get(k) is not None:
                if k == "backup" and isinstance(d[k], dict):
                    out[k] = [_candidate(d[k])]   # 11/4: 模型把 backup 写成单个 dict, 包装成 array
                elif k == "backup" and isinstance(d[k], list):
                    out[k] = [_candidate(x) for x in d[k]]
                else:
                    out[k] = d[k]
    return {k: v for k, v in out.items() if v is not None}


def validate_stage(stage, obj):
    """归一化 → 按阶段校验；返回 (normalized, errors, missing)。"""
    norm = normalize_stage(stage, obj)
    schema = CONTRACTS.get(stage, CONTRACTS["fast"])["schema"]
    errors = CC.validate(norm, schema)
    missing = [e.split("缺字段 ", 1)[1] for e in errors if "缺字段 " in e]
    return norm, errors, missing


def repair_prompt(stage, missing, raw, errors=None):
    errs = list(errors or [])
    return (f"只修格式，不新增分析、不改变已有结论。上一答校验错误：{errs or '无'}；缺字段：{missing or '无'}。\n"
            f"逐条修：字段缺失就补；类型错就改类型（尤其 confidence.n 必须是单个整数，不是整数就删掉 n，把说明放 reason）。\n"
            f"是哪个候选(main/candidates/backup 的第几个)缺/错就只改那里，其他原样保留。\n"
            f"按本阶段契约输出一个完整 ```json 代码块；不要调用工具。\n"
            f"上一答原文：\n{raw[-12000:]}\n" + prompt_block(stage))
