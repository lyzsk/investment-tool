#!/usr/bin/env python
# cruise_loop.py — 2026-10-04 用户拍板: 弃 cron, 巡航改脚本内自循环 + API window 错误顺延。
# 用户原话: "我们需要保证的不是cron而是产物, 以及api消耗导致的窗口限制,
#           保证最终能够跑backfill至少150天就行了" / "遇到api计费window错误的时候顺延"
#
# 机制(10/4 二版, 适配 backfill 两段分离改造——用户: "下载results和sum+distill分开, 好做判断"):
#   下载轮(--max 15 --ignore-window --stage download)连跑, 轮间 2min, 纯产 results 零 LLM。
#   每轮后试一次 --llm-batch(md+distill 欠账分 chunk 单会话顺序跑); 欠账 0 时它秒退不耗 token。
#   window 错误(usage limit/5-hour/429/quota)只可能出现在 llm-batch 输出里 → 顺延 45min 再试;
#   下载轮不受影响继续跑(下载/ASR/VLM 不耗 LLM API)。
#   待办清空(下载轮报 待办=0)→最后一轮 llm-batch 清欠→总账退出。
#   PAUSE 由 backfill 内部闸处理; 撞实例锁等 10min; 连续 3 轮零进展→BLOCKED 停;
#   终点 2026-10-07 12:30 或新增>=150 天→收官 llm-batch+总账。
import datetime as dt
import re
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PY = sys.executable  # 由 venv python 启动, 子进程同源
BACKFILL = SCRIPT_DIR / "backfill_bilibili.py"  # 10/7 更名(原 backfill_bilibili.py)
CRUISE_LOG = SCRIPT_DIR / "cruise.log"
PAUSE_FILE = SCRIPT_DIR / "PAUSE"

TARGET_NEW = 150                                   # 至少新回填 150 天(10/4 用户定)
DEADLINE = dt.datetime(2026, 10, 7, 12, 30)        # 巡航终点(用户出门窗口)
WINDOW_RE = re.compile(r"usage limit|5-hour|429|quota", re.I)
CONTENTION = "已有实例在跑"
WINDOW_DEFER_S = 2700                              # window 错误顺延 45min(10/4 用户: 顺延不跳过)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # nohup 重定向下 print 走控制台 GBK 会混码
sys.path.insert(0, str(SCRIPT_DIR))
from backfill_bilibili import scan_done  # noqa: E402  判真唯一事实=results 扫描


def clog(msg: str):
    line = f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [cruise] {msg}"
    print(line, flush=True)
    with open(CRUISE_LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def full_done_count() -> int:
    _, full = scan_done()
    return len(full)


def run_round(args: list[str]) -> str:
    """跑一轮 backfill, 逐行 tee cruise.log, 返回合并输出供模式扫描。无超时(挂机脚本)。"""
    p = subprocess.Popen(
        [PY, str(BACKFILL)] + args,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", cwd=str(SCRIPT_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    buf = []
    with open(CRUISE_LOG, "a", encoding="utf-8") as f:
        for line in p.stdout:
            f.write(line)
            buf.append(line)
    p.wait()
    return "".join(buf)


def sleep_chunked(sec: float):
    end = time.time() + sec
    while time.time() < end:
        if PAUSE_FILE.exists():
            return  # PAUSE 出现提前醒, 回主循环顶待命
        time.sleep(min(30, end - time.time()))


def try_llm_batch() -> bool:
    """跑一轮 LLM 段(欠账 0 时秒退)。返回 True=命中 window 限(调用方顺延)。"""
    out = run_round(["--llm-batch"])
    if WINDOW_RE.search(out):
        clog(f"llm-batch 命中 API window 限: 顺延 {WINDOW_DEFER_S // 60}min(欠账留账不跳过)")
        return True
    return False


def main():
    clog(f"巡航启动: 目标新增>={TARGET_NEW} 天, 终点 {DEADLINE}, window 错误=顺延不跳过, 下载/LLM 两段分离")
    baseline = full_done_count()
    clog(f"基线 full_done={baseline}")
    streak = 0
    todo_empty = False
    while dt.datetime.now() < DEADLINE:
        gained = full_done_count() - baseline
        if gained >= TARGET_NEW:
            clog(f"目标达成: 新增 {gained} 天 >= {TARGET_NEW}")
            break
        if PAUSE_FILE.exists():
            time.sleep(60)
            continue
        if not todo_empty:
            out = run_round(["--max", "15", "--ignore-window", "--stage", "download"])
            if CONTENTION in out:
                clog("撞实例锁(另一 backfill 在跑), 等 10min")
                sleep_chunked(600)
                continue
            new_gained = full_done_count() - baseline
            streak = 0 if new_gained > gained else streak + 1
            if streak >= 3:
                clog(f"BLOCKED: 连续 3 轮零进展(新增仍 {new_gained}), 停循环待人工")
                return
            if re.search(r"待办=0", out):
                todo_empty = True
                clog("下载待办清空, 转入纯 LLM 清欠阶段")
        # LLM 段: 每轮试一次(欠账 0 秒退); window 限=顺延 45min, 期间下载轮照跑
        if try_llm_batch():
            sleep_chunked(WINDOW_DEFER_S)
        elif todo_empty:
            break  # 下载清空+LLM 无 window 限(欠账已清或静默失败留账)→收官
        else:
            sleep_chunked(120)
    # 收官: 最后一轮 llm-batch 清欠 + 总账
    if not PAUSE_FILE.exists():
        clog("收官 llm-batch 清欠")
        try_llm_batch()
    gained = full_done_count() - baseline
    reason = "到点收官" if dt.datetime.now() >= DEADLINE else ("待办清空" if todo_empty else "目标达成")
    clog(f"总账: {reason}, 本轮巡航新增 {gained}/{TARGET_NEW} 天, full_done 总计 {full_done_count()}")


if __name__ == "__main__":
    main()
