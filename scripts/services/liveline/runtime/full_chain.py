# -*- coding: utf-8 -*-
"""slow_full：从 fast 之前的 01+02 会话分叉，独立 03→04→06；05 机械执行。

11/3 重做：03 辩论 / 04 候选 / 06 决策各自契约；单步失败不拖垮后续，失败原文落盘。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "ontology" / "knowledge"), str(Path(__file__).resolve().parent)]
from mentor_consult import (CONFIG, build_pack, consult_id, record_consult, write_failure, ask_contract, StageFormatError)  # noqa: E402
import stage_contracts as SC  # noqa: E402
from session import V2Session, NO_TOOLS  # noqa: E402
from store import KnowledgeStore  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import claude_call as CC  # noqa: E402

BASE_SCHEMA = SC.WIRE_SCHEMA


def new_session(day, out, skill, schema=BASE_SCHEMA, call_fn=None):
    return V2Session(day, out, call_fn=call_fn or CC.call, system=(f"你只模拟用户点名的 {skill}，不混入其他导师人格。输出是候选系统BS，不是导师真人BS，不自动交易。"
                                      "01/02共享后，slow从fast前分叉独立03→04→06。公共知识只按认识论标记引用，额外数据只允许./q。"),
                     tag=f"consult-{skill}-full", schema=schema,
                     allowed_tools=["Bash(./q:*)"], disallowed_tools=[x for x in NO_TOOLS if x != "Bash"])


def prompt_base(pack):
    """只建立 01/02 上下文，不让 base 先做一次决策，避免污染 03 的独立性。"""
    body = json.dumps(pack, ensure_ascii=False)
    return ("只建立 01+02 共享上下文：不分析、不决策、不调用工具。先输出 JSON：{\"status\":\"ok\"}。\n"
            "时间语义：market_state.memory 是 T-1 及更早（记忆/纪律/打法，不是现在）；market_state.now / live02 是 T 日 as_of（每个值带 t/source/age_s/stale）；"
            "now.themes 是 ≤as_of 的涨停题材热度（exact=同标签群体；concepts=按+拆开、一只票可进多个，不等于独立家数），now.flow 是 ≤as_of 的行业/概念板块主力净流入（5 分钟一次）；"
            "now.midday 是午评/午间涨停分析（按 CLS 电报发布时间 as-of；02 只有摘要/标题，01 有全文）；"
            "now.market_context 是 A股指数 + 日经/KOSPI/恒生科技 + A50/小纳指 + 隔夜外围，每项带 t/source/age；"
            "两者冲突以 now 为准，并写差异；不要把 memory 的涨停家数/板高当成现在。facts01 里的信号是索引，明细用 ./q signals 按类型/时段查。\n"
            "以下是事实包，后续 03/04/06 直接引用：\n```json\n" + body + "\n```")


def full_slow(store, skill, code, question, day, at, out_root, pack_builder=None, timeout_s=None, effort=None, call_fn=None):
    out_root = Path(out_root)
    cid = consult_id(day, skill, code, question)
    out_dir = out_root / skill / cid
    timeout_s = timeout_s or CONFIG["slow"]["timeout_s"]
    effort = effort or CONFIG["slow"]["effort"]
    try:
        pack = json.loads((out_dir / "pack.json").read_text(encoding="utf-8"))
    except OSError:
        pack = (pack_builder or build_pack)(store, skill, code, question, day, at)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "pack.json").write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
        (out_dir / "01_facts.md").write_text(str(pack.get("facts01") or ""), encoding="utf-8")
        (out_dir / "02.md").write_text("```json\n" + json.dumps({"market_state": pack.get("market_state"), "live02": pack.get("live02"),
                                                                 "decision_windows": pack.get("decision_windows"),
                                                                 "knowledge_context": (pack.get("knowledge") or {}).get("context")},
                                                                ensure_ascii=False, indent=1) + "\n```\n", encoding="utf-8")

    # 03 从 fast 之前分叉：base 会话必须按 consult_id 隔离，不能按 skill 共享(否则不同票串 01+02)
    base_dir = out_dir / "base"
    base_state = {"sid": "", "cost_cum": 0.0}
    try:
        base_state = json.loads((base_dir / "session.json").read_text(encoding="utf-8"))
    except OSError:
        base_ses = new_session(day, base_dir, skill, BASE_SCHEMA, call_fn=call_fn)
        try:
            ask_contract(base_ses, prompt_base(pack), "base", "base", CONFIG["fast"]["timeout_s"], CONFIG["fast"]["effort"])
            base_state = base_ses.st
        except (RuntimeError, StageFormatError) as e:
            write_failure(base_dir, "base", e, base_ses)

    ses = new_session(day, out_dir / "slow", skill, call_fn=call_fn)
    prompts = [
        ("slow03", "独立03：此分支从fast之前分叉，不知道也不采用fast结论。对当前标的和指定skill做最强多方/空方、反例、skill适用性审查。"
                   "如果 pack.prev_decision 存在：先写上次决策是什么（stance/action/invalid_if）、since_prev 这十几分钟价格/量/高低/信号变了什么、维持还是改判；不要重复上次全文。"
                   + SC.prompt_block("slow03")),
        ("slow04", "独立04：只根据03和共享01+02，给最多3个方向，明确主选/备选、证据、置信、失效条件。"
                   + SC.prompt_block("slow04")),
        ("slow06", "独立06：根据04形成操作版本。需要操作时给明确orders(side/price/qty/op/why)，05由代码做G1~G7，不自动成交。"
                   + SC.prompt_block("slow06")),
    ]
    results, total = {}, 0.0
    for stage, instruction in prompts:
        cost = 0.0
        try:
            if stage == "slow03" and base_state.get("sid") and not ses.st.get("sid"):
                try:
                    r = ask_contract(ses, instruction, stage, stage, timeout_s, effort,
                                     fork_from=base_state["sid"], parent_cost=base_state.get("cost_cum") or 0.0)
                except StageFormatError:
                    raise
                except RuntimeError:
                    # 旧 base 会话已不可 resume：03 自带事实包重开，不让 02→03 断在这里
                    r = ask_contract(ses, prompt_base(pack) + "\n\n" + instruction, stage, stage, timeout_s, effort)
            else:
                # base 不可用时，把事实包附在 03 的第一条消息里；04/06 沿用同一会话
                prompt = instruction if ses.st.get("sid") or stage != "slow03" else (prompt_base(pack) + "\n\n" + instruction)
                r = ask_contract(ses, prompt, stage, stage, timeout_s, effort)
            if ses.st.get("turns"):
                cost = ses.st["turns"][-1].get("usd") or 0
            results[stage] = r.parsed
            record_consult(store, pack, r.parsed, stage, cid, out_dir, cost, raw=getattr(r, "result", ""))
        except (RuntimeError, StageFormatError) as e:
            # 单步失败不拖垮全链: 03 挂了仍让 04/06 在同一会话里独立评审(不伪造该步结论)
            results[stage] = {"status": "failed", "error": str(e)}
            write_failure(out_dir, stage, e, ses)
            if ses.st.get("turns"):
                cost = ses.st["turns"][-1].get("usd") or 0
        total += cost
    # 11/5: record_consult 落盘的 slow06.json 是过了 G1~G7 的版本(含 order_gate/rejected/qty_fix)；
    #        聚合 slow.json 与返回值必须用它，不能再用 raw slow06(否则 350/150 这种非法数量会漏到推送)
    doc06 = None
    try:
        doc06 = json.loads((out_dir / "slow06.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    validated = (doc06 or {}).get("decision") or results.get("slow06")
    ok06 = isinstance(validated, dict) and validated.get("stance")
    stage_failed = [k for k, v in results.items() if isinstance(v, dict) and v.get("status") == "failed"]
    payload = {"status": "ok" if (ok06 and not stage_failed) else "partial", "decision": validated,
               "stages": results, "failed_stages": stage_failed, "cost_usd": total}
    if ok06 and doc06 is not None:
        payload["case"] = doc06.get("case")
        (out_dir / "slow.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        (out_dir / "slow_partial.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"executed": True, "status": payload["status"], "stage": "slow_full", "consult_id": cid,
            "session_id": ses.st["sid"], "forked_from": base_state.get("sid") or "", "cost_usd": total,
            "decision": validated, "stages": results, "failed_stages": payload.get("failed_stages")}
