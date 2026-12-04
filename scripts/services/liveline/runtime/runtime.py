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


def _pool_health(day):
    """11/9 晚用户令: 盯盘池连续为空自动检查。
    读 picker_changes.jsonl 最近 3 条; 全部 n_st+n_cb=0 判池子空。返回 (ok, last)。"""
    f = ROOT / "results" / "_live" / day / "picker_changes.jsonl"
    try:
        lines = f.read_text(encoding="utf-8").strip().splitlines()[-6:]
        if not lines:
            return True, {}
        recent = [json.loads(x) for x in lines]
        tail = recent[-3:] if len(recent) >= 3 else recent
        empty = all((r.get("n_st", 0) + r.get("n_cb", 0)) == 0 for r in tail)
        return (not empty), (recent[-1] if recent else {})
    except (OSError, ValueError, IndexError):
        return True, {}


def _restart_signals(day, why):
    """池子空但进程还在: 杀掉旧进程让下一次 start 重拉(11/9 晚起从末尾前 8MB 读, 1~2 分钟恢复); 10 分钟冷却。"""
    import psutil
    import time
    sf = ROOT / "scripts" / "temp" / "signals_restart.json"
    try:
        last = float(json.loads(sf.read_text(encoding="utf-8")).get("at") or 0)
    except (OSError, ValueError, TypeError):
        last = 0.0
    if time.time() - last < 600:
        return []
    pids = running("services/liveline/internal/signals.py")
    for pid in pids:
        try:
            p = psutil.Process(pid)
            p.terminate()
            try:
                p.wait(timeout=3)
            except psutil.TimeoutExpired:
                p.kill()
                p.wait(timeout=2)
        except (psutil.Error, OSError):
            pass
    if pids:
        log(f"盯盘池异常，已终止 signals pid={pids}（{why}）")
        try:
            sf.write_text(json.dumps({"at": time.time(), "why": why}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return pids


def _preflight(day):
    """11/10：09:10 每日盘前自检，不等开盘后才暴露导入/数据断链。每天只跑一次。"""
    sf = ROOT / "results" / "_live" / day / "preflight.json"
    if sf.exists():
        return
    checks = {}
    for name, rel in [("signal_context", "services/liveline/internal"),
                      ("case_retrieval", "../ontology/core"),
                      ("auction_pattern", "services/market/internal"),
                      ("regime_intraday", "services/market/internal")]:
        try:
            path = ROOT / "scripts" / rel if not rel.startswith("..") else ROOT / "scripts" / "ontology" / "core"
            sys.path.insert(0, str(path))
            __import__(name)
            checks[name] = True
        except Exception as e:   # noqa: BLE001
            checks[name] = repr(e)
    for name, p in [("watchlist", ROOT / "scripts/services/liveline/internal/watchlist_user.json"),
                    ("intraday_data", ROOT / "downloads/market/regime/regime_intraday.json"),
                    ("auction_data", ROOT / "downloads/market/auction_pattern.json")]:
        checks[name] = bool(p.exists() and p.stat().st_size)
    checks["push_bus_running"] = bool(running("utils/hermes/push_bus.py"))
    ok = all(v is True for v in checks.values())
    out = {"date": day, "at": dt.datetime.now().isoformat(timespec="seconds"), "ok": ok, "checks": checks}
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"盘前自检 {'OK' if ok else 'FAIL'}: {checks}")
    if not ok:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "utils" / "hermes"))
            import wx_send
            wx_send.send(f"【09:10 盘前自检失败】{day}：{json.dumps(checks, ensure_ascii=False)}", src="live_preflight", wait=120)
        except Exception as e:   # noqa: BLE001
            log(f"盘前自检推送失败 {e!r}")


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


_KLINE_LEAD = {"09:58": "10:00", "09:59": "10:00", "10:28": "10:30", "10:29": "10:30",
               "11:28": "11:30", "11:29": "11:30", "13:58": "14:00", "13:59": "14:00"}


def _ensure_kline_similar(day, hm):
    """盘中 K 线相似预计算：在 10:00/10:30/11:30/14:00 前 1~2 分钟跑，
    让 signal_grade._kline 查得到 kline_similar_<D>_<HHMM>.json。零 token。"""
    at = _KLINE_LEAD.get(hm)
    if not at:
        return []
    out = ROOT / "results" / "_live" / day / f"kline_similar_{day}_{at.replace(':', '')}.json"
    if out.exists():
        return []
    try:
        if (out.parent / f".kline_similar_{at.replace(':', '')}.try").exists():
            import time
            if time.time() - (out.parent / f".kline_similar_{at.replace(':', '')}.try").stat().st_mtime < 240:
                return []
    except OSError:
        pass
    try:
        (out.parent / f".kline_similar_{at.replace(':', '')}.try").write_text(dt.datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    except OSError:
        pass
    return start("tools/research/build_kline_similar.py",
                 ["--date", day, "--pool", "--live", "--at", at, "--peers"],
                 ROOT / "scripts" / "temp" / f"kline_similar_{day}_{at.replace(':', '')}.log")


def ensure(day, at=None):
    if mode() == "v1":
        return []
    import a_rules as AR
    hm = at or dt.datetime.now().strftime("%H:%M")
    if not AR._is_trade_day_fallback(day) or not ("08:54" <= hm <= "15:05"):
        return []
    started = []
    if "09:10" <= hm <= "09:20":
        _preflight(day)
    started += start("services/liveline/internal/signals.py", ["--run", day], ROOT / "scripts" / "temp" / f"signals_{day}.log")
    if "09:58" <= hm <= "14:00":
        started += _ensure_kline_similar(day, hm)
    # 11/9 晚用户令: 池子连续为空 → 项目自行检查修复(重启 signals), 不只告警; 09:45 前数据未积累, 不查
    if "09:45" <= hm <= "14:55" and running("services/liveline/internal/signals.py"):
        ok_pool, last_pool = _pool_health(day)
        if not ok_pool:
            _restart_signals(day, f"n_st={last_pool.get('n_st')} n_cb={last_pool.get('n_cb')} t={last_pool.get('t')}")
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
