# -*- coding: utf-8 -*-
"""engine/runner.py — 统一 worker 调用器（11/7 架构层；零 token）

所有 services 调旧脚本/新 worker 都走这里：解析运行时（venv python / node）、限制超时、统一返回
{ok, trace_id, exit, cmd, stdout, stderr}。之后把旧脚本物理搬走时，只改这里的 script 路径。

用法（代码）:
    from engine.runner import run
    run("python", "scripts/services/market/internal/regime_day.py", ["--since", "2024-06-01"], timeout=600)
"""
import datetime as dt
import json
import os
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENV_PY = ROOT / "scripts" / ".venv" / "Scripts" / "python.exe"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def python_exe():
    return str(VENV_PY) if VENV_PY.exists() else "python"


def _cmd(runtime, script, args):
    script = str(script)
    if not script.startswith("scripts/"):
        script = "scripts/" + script.lstrip("/\\")
    p = ROOT / script
    if not p.exists():
        raise FileNotFoundError(f"脚本不存在: {p}")
    if runtime == "python":
        return [python_exe(), "-X", "utf8", str(p), *[str(a) for a in args]]
    if runtime == "node":
        return ["node", str(p), *[str(a) for a in args]]
    return [runtime, str(p), *[str(a) for a in args]]


def run(runtime, script, args=None, timeout=300, cwd=None, dry=False, env=None):
    """执行一个 worker；返回结构化结果。dry=True 只返回命令，不执行。"""
    trace_id = uuid.uuid4().hex[:16]
    cmd = _cmd(runtime, script, args or [])
    out = {"ok": False, "trace_id": trace_id, "runtime": runtime, "cmd": cmd,
           "started_at": dt.datetime.now().isoformat(timespec="seconds")}
    if dry:
        out.update(ok=True, dry=True)
        return out
    e = dict(os.environ)
    e.setdefault("PYTHONIOENCODING", "utf-8")
    if env:
        e.update(env)
    try:
        r = subprocess.run(cmd, cwd=str(cwd or ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=e, creationflags=NOWIN)
        out.update(ok=r.returncode == 0, exit=r.returncode,
                   stdout=(r.stdout or "")[-20000:], stderr=(r.stderr or "")[-8000:])
    except subprocess.TimeoutExpired as ex:
        out.update(exit=-1, error=f"timeout {timeout}s", stdout=(ex.stdout or "")[-2000:], stderr=(ex.stderr or "")[-2000:])
    except Exception as ex:   # noqa: BLE001
        out.update(exit=-1, error=f"{type(ex).__name__}: {ex}")
    out["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
    return out


def to_json(result):
    return json.dumps(result, ensure_ascii=False)
