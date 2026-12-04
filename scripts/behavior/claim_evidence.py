# -*- coding: utf-8 -*-
"""Stop：完成声明必须有同轮真实证据；没有则要求补证，不做行为分。"""
import json
import re
import sys

from hook_common import fail_open, log, stdin_json

EVENT = "claim_evidence"
CLAIM = re.compile(r"已完成|已改好|已修好|已推送|已落盘|已生成|已修复|已写入|已解决")
EVIDENCE_CMD = re.compile(r"\b(assert|pytest|unittest|test|check|verify|settle|eval|diff|stat|ls|dir|wc|cat|head|tail|grep|rg|findstr|Select-String)\b", re.I)
PUSH_OK = re.compile(r"message_id|delivery|success|Sent to|\"ok\"\s*:\s*true|推送.*(成功|已发)", re.I)


def read_rows(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.strip():
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def texts(row, kind="text"):
    content = (row.get("message") or {}).get("content")
    if isinstance(content, str):
        return content if kind == "text" else ""
    if not isinstance(content, list):
        return ""
    return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == kind)


def real_user(row):
    if row.get("type") != "user" or row.get("tool_use_id"):
        return False
    content = (row.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "text" for b in content)


def result_text(row):
    content = (row.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict))
    return ""


def successful_results(rows):
    """收集 tool_result。当前 harness 把 tool_use_id/is_error 放在 content block 内，
    旧格式放在行顶层；两种都认，避免把真实证据漏成 no_evidence。"""
    out = {}
    for row in rows:
        if row.get("type") != "user":
            continue
        content = (row.get("message") or {}).get("content")
        blocks = content if isinstance(content, list) else []
        if not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
            tid = row.get("tool_use_id")
            if not tid:
                continue
            blocks = [{"type": "tool_result", "tool_use_id": tid,
                       "content": result_text(row), "is_error": row.get("is_error")}]
        for b in blocks:
            if not isinstance(b, dict) or b.get("type") != "tool_result":
                continue
            tid = b.get("tool_use_id") or row.get("tool_use_id")
            if not tid:
                continue
            text = b.get("content")
            if isinstance(text, list):
                text = "\n".join(str(x.get("text") or "") for x in text if isinstance(x, dict))
            text = str(text or "")
            ok = not (b.get("is_error") or row.get("is_error")) and not re.search(
                r"Traceback|Exit code\s+[1-9]|command failed|Error:", text, re.I)
            out[tid] = (ok, text)
    return out


def evidence(rows):
    results = successful_results(rows)
    for row in rows:
        if row.get("type") != "assistant":
            continue
        for block in (row.get("message") or {}).get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            ok, _ = results.get(block.get("id"), (False, ""))
            if not ok:
                continue
            name = block.get("name")
            inp = block.get("input") or {}
            if name in ("Read", "Grep"):
                return "Read/Grep 回读"
            if name == "Bash":
                cmd = inp.get("command") or ""
                if EVIDENCE_CMD.search(cmd) and "py_compile" not in cmd:
                    return "命令验证"
    for ok, text in successful_results(rows).values():
        if ok and PUSH_OK.search(text):
            return "推送回执"
    return ""


def main():
    d = stdin_json()
    rows = list(read_rows(d["transcript_path"]))
    start = max((i for i, r in enumerate(rows) if real_user(r)), default=0)
    turn = rows[start:]
    claims = "\n".join(texts(r) for r in turn if r.get("type") == "assistant")
    if not CLAIM.search(claims):
        return 0
    why = evidence(turn)
    if not why:
        print("你有完成类声明，但本轮没有可核对证据。请补充文件/diff/领域断言/日志回执；仅 py_compile 不算功能验证。", file=sys.stderr)
        log(EVENT, decision="block", why="no_evidence")
        return 2
    log(EVENT, decision="allow", why=why)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        fail_open(EVENT, exc)
        sys.exit(0)
