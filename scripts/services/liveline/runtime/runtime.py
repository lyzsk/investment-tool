# -*- coding: utf-8 -*-
"""live v2 独立机械 runtime：拉起 signals + push_bus + minute_live + thread_watch + recall，不启动任何旧模型链。

LIVE_RUNTIME=liveline 时生效；旧 v1 时本脚本什么都不做。
计划任务 InvestmentToolLiveV2Runtime 每个工作日 08:54 调 --ensure；check md --only mix 每 5 分钟兜底；
11/7 起 planned_dialogues 每分钟 also calls ensure（作为分钟线/线程盯盘的心跳重拉）。
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PY = ROOT / "scripts" / ".venv" / "Scripts" / "python.exe"
LOG = ROOT / "scripts" / "temp" / "liveline_runtime.log"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))


def flag(name, default=""):
    if os.environ.get(name) is not None:
        return os.environ[name]
    try:
        for line in (ROOT / "scripts" / "utils" / "llm" / "chain_flags.txt").read_text(encoding="utf-8").splitlines():
            k, _, value = line.split("#")[0].partition("=")
            if k.strip() == name:
                return value.strip()
    except OSError:
        pass
    return default


def mode():
    return (flag("LIVE_RUNTIME", "liveline") or "liveline").strip().lower()


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)


def running(script):
    """返回命令行确实含该脚本的 PID；venv launcher+子进程是一对，不算双实例。"""
    import psutil
    out = []
    for p in psutil.process_iter():
        try:
            if any(a.replace("\\", "/").endswith(script) for a in (p.cmdline() or [])):
                out.append(p.pid)
        except (psutil.Error, OSError):
            pass
    return out


def start(script, args, log_path):
    pids = running(script)
    if pids:
        return []
    target = ROOT / "scripts" / script
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as out:
        p = subprocess.Popen([str(PY), "-X", "utf8", str(target), *args], cwd=str(ROOT),
                             creationflags=NOWIN, stdout=out, stderr=subprocess.STDOUT)
    log(f"拉起 {script} pid={p.pid}")
    return [p.pid]


def _minute_health(day):
    """分钟线心跳：last_write 超过 120s 视为断流；交易时段由 ensure 负责重拉。"""
    f = ROOT / "scripts" / "temp" / "minute_live.heartbeat.json"
    try:
        hb = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, {}
    if str(hb.get("day") or "") != str(day):
        return False, hb
    try:
        age = (dt.datetime.now() - dt.datetime.fromisoformat(str(hb.get("at")))).total_seconds()
    except ValueError:
        return False, hb
    return age <= 120, {**hb, "age_s": round(age, 1)}


def _restart_minute(day):
    """心跳断了但进程还在：先杀旧进程，下一次 start 会重拉。"""
    import psutil
    pids = running("services/market/internal/minute_live.py")
    for pid in pids:
        try:
            p = psutil.Process(pid)
            p.terminate()
            try:
                p.wait(timeout=3)
            except psutil.TimeoutExpired:
                p.kill()
                p.wait(timeout=2)
            log(f"minute_live 心跳断流，已终止 pid={pid}")
        except (psutil.Error, OSError):
            pass
    try:
        (ROOT / "scripts" / "temp" / "minute_live.pid").unlink()
    except OSError:
        pass
    return pids


def ensure(day, at=None):
    if mode() == "v1":
        return []
    import a_rules as AR
    hm = at or dt.datetime.now().strftime("%H:%M")
    if not AR._is_trade_day_fallback(day) or not ("08:54" <= hm <= "15:05"):
        return []
    started = []
    started += start("services/liveline/internal/signals.py", ["--run", day], ROOT / "scripts" / "temp" / f"signals_{day}.log")
    if flag("PUSH_BUS", "1") == "1":
        started += start("utils/hermes/push_bus.py", ["--run", day], ROOT / "scripts" / "temp" / f"push_bus_{day}.out")
    # 11/7 P0：分钟线归 live runtime 管；心跳断流就重拉，不再只靠 check_md 的 --ensure。
    if "09:25" <= hm <= "15:05":
        ok, hb = _minute_health(day)
        if not ok and running("services/market/internal/minute_live.py"):
            _restart_minute(day)
        started += start("services/market/internal/minute_live.py", ["--run", "--date", day],
                         ROOT / "scripts" / "temp" / f"minute_live_{day}.log")
    # 11/7 P1：零 token 线程盯盘（invalid_if/next_check → 微信提醒）
    if flag("THREAD_WATCH", "1") == "1" and "09:20" <= hm <= "15:05":
        started += start("services/liveline/runtime/thread_watch.py", ["--run", "--date", day],
                         ROOT / "scripts" / "temp" / f"thread_watch_{day}.log")
    if flag("THREAD_RECALL", "1") == "1" and "09:20" <= hm <= "15:05":
        started += start("services/liveline/runtime/recall.py", ["--run", "--date", day],
                         ROOT / "scripts" / "temp" / f"recall_{day}.log")
    return started


def status(day):
    print(f"LIVE_RUNTIME={mode()}")
    for script in ("services/liveline/internal/signals.py", "utils/hermes/push_bus.py",
                   "services/market/internal/minute_live.py", "services/liveline/runtime/thread_watch.py",
                   "services/liveline/runtime/recall.py"):
        print(f"{script}: PID {running(script) or '没在跑'}")
    ok, hb = _minute_health(day)
    print(f"minute_live heartbeat: {'ok' if ok else 'STALE/MISSING'} {json.dumps(hb, ensure_ascii=False)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ensure", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    a = ap.parse_args()
    if a.ensure:
        print("PID", ensure(a.date))
    else:
        status(a.date)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
    sys.exit(main())
