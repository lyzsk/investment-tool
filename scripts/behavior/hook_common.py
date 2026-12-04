# -*- coding: utf-8 -*-
"""hooks 共用：只记事件，不做行为分。"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def norm(path):
    return os.path.normcase(os.path.normpath(os.path.abspath(path or "")))


def rel(path):
    try:
        return os.path.relpath(norm(path), str(ROOT)).replace("\\", "/")
    except ValueError:
        return norm(path).replace("\\", "/")


def day():
    return dt.date.today().isoformat()


def log(event, **kw):
    try:
        out = ROOT / "results" / "_live" / day() / "behavior_hooks.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        rec = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "event": event, **kw}
        with out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def stdin_json():
    return json.load(sys.stdin)


def tool_uses(transcript):
    if not transcript or not os.path.exists(transcript):
        return
    with open(transcript, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"tool_use"' not in line:
                continue
            try:
                row = json.loads(line)
            except (ValueError, TypeError):
                continue
            content = (row.get("message") or {}).get("content") or []
            if not isinstance(content, list):
                continue
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    yield block


def fail_open(event, exc):
    print(f"[{event}] hook 异常，放行但已记录: {exc!r}", file=sys.stderr)
    log(event, decision="fail_open", error=repr(exc))
