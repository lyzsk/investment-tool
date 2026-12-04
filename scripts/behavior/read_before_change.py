# -*- coding: utf-8 -*-
"""PreToolUse(Edit/Write/MultiEdit)：改已存在文件前必须看过同一完整路径。"""
import os
import re
import sys
from pathlib import Path

from hook_common import ROOT, fail_open, log, norm, rel, stdin_json, tool_uses

VIEW = re.compile(r"(^|[\s|;&(])(cat|head|tail|sed\s+-n|grep|rg|awk|more|less|nl|type|Get-Content|Select-String)\b", re.I)
EVENT = "read_before_change"


def path_in_command(cmd, target):
    full = norm(target)
    candidates = {full, full.replace("\\", "/"), rel(full)}
    for p in candidates:
        if p and re.search(r"(?<![\w./\\-])" + re.escape(p) + r"(?![\w./\\-])", cmd, re.I):
            return True
    return False


def viewed(transcript, target):
    target = norm(target)
    for block in tool_uses(transcript):
        name = block.get("name")
        inp = block.get("input") or {}
        p = inp.get("file_path") or inp.get("path") or ""
        if name in ("Read", "Grep") and p and norm(p) == target:
            return True
        if name == "Bash":
            cmd = inp.get("command") or ""
            if VIEW.search(cmd) and path_in_command(cmd, target):
                return True
    return False


def main():
    d = stdin_json()
    tool = d.get("tool_name") or ""
    target = (d.get("tool_input") or {}).get("file_path") or ""
    if tool not in ("Edit", "Write", "MultiEdit") or not target:
        return 0
    full = norm(target)
    if full.startswith(norm(str(ROOT / ".claude" / "settings"))):
        print("项目红线：模型不得直接修改 .claude/settings*，请给用户文本由其亲手贴。", file=sys.stderr)
        log(EVENT, decision="block", target=rel(full), why="settings_protected")
        return 2
    if not os.path.exists(full):
        log(EVENT, decision="allow", target=rel(full), why="new_file")
        return 0
    if not viewed(d.get("transcript_path"), full):
        print(f"改前未取景：{rel(full)}\n先用 Read/cat/sed/grep 查看这个完整路径，再修改。", file=sys.stderr)
        log(EVENT, decision="block", target=rel(full), why="not_viewed")
        return 2
    log(EVENT, decision="allow", target=rel(full), why="viewed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        fail_open(EVENT, exc)
        sys.exit(0)
