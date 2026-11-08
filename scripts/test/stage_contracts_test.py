# -*- coding: utf-8 -*-
"""阶段契约类型容错自测：confidence.n 字符串不再把 slow03 整步打死。

用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/stage_contracts_test.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime"), str(ROOT / "scripts" / "utils" / "lib")]
import stage_contracts as SC  # noqa: E402


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def debate(n):
    return {"bull": ["多"], "bear": ["空"], "evidence": ["构造"], "skill_fit": "适用", "verdict": "空",
            "confidence": {"raw": "中低", "n": n, "reason": "原推理"}, "invalid_if": "失效", "next_check": "下一查"}


def main():
    # 字符串整数 → 收成 int
    norm, errs, miss = SC.validate_stage("slow03", debate("9"))
    check("'9' -> int 9", norm["confidence"].get("n") == 9 and not errs, json.dumps(norm["confidence"], ensure_ascii=False))
    # 解释性字符串 → 删 n，原文进 reason，阶段不失败
    norm, errs, miss = SC.validate_stage("slow03", debate("R39 开−4~−2 档 n=9（子格 n=6）"))
    check("prose n does not fail", not errs and "n" not in norm["confidence"], str(errs[:3]))
    check("prose n kept in reason", "R39 开−4~−2" in norm["confidence"].get("reason", ""), norm["confidence"].get("reason", "")[:120])
    # 区间/浮点/布尔
    norm, errs, _ = SC.validate_stage("slow03", debate("6~9"))
    check("range n -> no n", not errs and "n" not in norm["confidence"], str(norm["confidence"]))
    norm, errs, _ = SC.validate_stage("slow03", debate(6.0))
    check("6.0 -> int 6", norm["confidence"].get("n") == 6 and not errs, str(norm["confidence"]))
    norm, errs, _ = SC.validate_stage("slow03", debate(True))
    check("bool n -> no n", not errs and "n" not in norm["confidence"], str(norm["confidence"]))
    # 真实失败样本（09:50 slow03.raw.md）现在应能校验通过
    rawf = ROOT / "results" / "_replay" / "live_2026-11-06_model1" / "consult" / "liuyiqing" / "ab10480070b6f845" / "slow03.raw.md"
    if rawf.exists():
        import claude_call as CC
        obj, e = CC.extract_json_block(rawf.read_text(encoding="utf-8"))
        norm, errs, miss = SC.validate_stage("slow03", obj)
        check("real 09:50 raw now validates", not e and not errs, f"extract={e} errors={errs[:3]}")
    # prompt / repair 必须提前带类型约束和具体错误
    check("prompt has type rules", "confidence 必须是对象" in SC.prompt_block("slow03") and "单个整数" in SC.prompt_block("slow03"))
    rp = SC.repair_prompt("slow03", [], "x", errors=["$.confidence.n: 类型应为 integer, 实为 str"])
    check("repair carries type error", "confidence.n" in rp and "integer" in rp, rp[:200])
    print("\nstage contracts selftest: ALL PASS")


if __name__ == "__main__":
    main()
