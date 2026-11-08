#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""manual_backfill.py — B站历史视频手动补跑(10/12 用户定: 不做定时, 用户说了才跑; 三 UP 串行)

流程: ①GPU 段: 逐个 UP 经应用接口改 sys_job 140 参数 → runOnce → 轮询 sys_job_log 出现新行(任务结束才写)=该 UP 完,
      再下一个(一次只一个 UP 占显存) ②LLM 段: 逐个 UP 跑 backfill_bilibili.py --llm-batch(sum 写 md → distill, 一次一个 claude -p)
任务 140 cron=2099(永不自动触发), 只能靠本脚本/手动 runOnce 跑。补跑范围=--from 起(默认 2025-01-07=md 最早一天 md/2025S1/2025-01-07.md), 引擎按发布时间新→旧挑未做的视频。
截止时刻(默认 06:30): 过了就不再开新的 UP/新的 claude 会话, 防影响次日 07:30 的 0915 链。

用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/document/bilibili_backfill/manual_backfill.py [--per-up 2] [--ups taoge,qushitiange,lubenyuan]
      [--from 2025-01-07] [--deadline 06:30] [--skip-gpu] [--skip-llm]
"""
import argparse, json, re, subprocess, sys, time, urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
API = "http://localhost:8888/api/quartz"
JOB_ID = 140
PY = str(ROOT / "scripts/.venv/Scripts/python.exe")


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def db():
    import pymysql
    yml = (ROOT / "inv-admin/src/main/resources/application.yml").read_text(encoding="utf-8")
    pw = re.search(r"password:\s*\"?([^\"\r\n]+)", yml).group(1).strip()
    return pymysql.connect(host="localhost", port=3306, user="root", password=pw, database="investment_tool",
                           charset="utf8mb4", autocommit=True)


def last_log_id(cur):
    cur.execute("select coalesce(max(id),0) from sys_job_log where job_handler_name='bilibiliBackfillHandler'")
    return cur.fetchone()[0]


def post(path, body=None):
    data = json.dumps(body, ensure_ascii=True).encode() if body is not None else b""   # Git Bash 下中文请求体会 400, 一律 ASCII 转义
    req = urllib.request.Request(API + path, data=data, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        j = json.loads(r.read().decode("utf-8"))
    if str(j.get("code")) != "200":
        raise RuntimeError(f"{path} 失败: {j}")


def past(deadline):
    return datetime.now().strftime("%H:%M") >= deadline and datetime.now().hour < 12   # 只管凌晨这一段


def gpu_phase(ups, per_up, frm, deadline):
    conn = db(); cur = conn.cursor()
    cur.execute("select job_name, job_group, cron_expression, misfire_policy from sys_job where id=%s", (JOB_ID,))
    name, group, cron, misfire = cur.fetchone()
    for up in ups:
        if past(deadline):
            log(f"已过截止 {deadline}, 不再开新的 UP(剩 {up} 起未跑)")
            break
        param = f"--up {up} --enqueue {per_up} --from {frm} --process {per_up}"
        post("/update", {"id": JOB_ID, "jobName": name, "jobGroup": group, "jobHandlerName": "bilibiliBackfillHandler",
                         "jobHandlerParam": param, "retryCount": 0, "retryInterval": 0, "cronExpression": cron,
                         "misfirePolicy": misfire, "status": 0})
        before = last_log_id(cur)
        post(f"/runOnce?id={JOB_ID}")
        log(f"GPU 段 {up}: 已触发({param}), 等任务结束...")
        t0 = time.time()
        while True:
            time.sleep(30)
            cur.execute("select id, status, execution_time, left(job_message,300) from sys_job_log "
                        "where job_handler_name='bilibiliBackfillHandler' and id>%s order by id limit 1", (before,))
            row = cur.fetchone()
            if row:
                log(f"GPU 段 {up}: 结束 status={'成功' if row[1] == 0 else '失败'} 用时 {(time.time() - t0) / 60:.0f}min | {row[3]}")
                break
            if time.time() - t0 > 3 * 3600:
                log(f"GPU 段 {up}: 3 小时未结束, 停止等待(任务可能仍在跑, 不再触发下一个 UP)")
                return
    conn.close()


def llm_phase(ups, per_up, deadline):
    for up in ups:
        if past(deadline):
            log(f"已过截止 {deadline}, 不再开新的 claude 会话(剩 {up} 起未跑, 次晚 check md 会接着清)")
            break
        lf = ROOT / f"scripts/temp/manual_backfill_{datetime.now():%m%d}_{up}.log"
        log(f"LLM 段 {up}: sum+distill 开始 → {lf.name}")
        with open(lf, "w", encoding="utf-8") as fh:
            r = subprocess.run([PY, "-X", "utf8", "scripts/services/document/bilibili_backfill/backfill_bilibili.py", "--up", up,
                                "--llm-batch", "--max", str(per_up)], cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        tail = [l for l in lf.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()][-2:]
        log(f"LLM 段 {up}: exit={r.returncode} | " + " / ".join(tail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-up", type=int, default=2)
    ap.add_argument("--ups", default="taoge,qushitiange,lubenyuan")
    ap.add_argument("--from", dest="frm", default="2025-01-07")
    ap.add_argument("--deadline", default="06:30")
    ap.add_argument("--skip-gpu", action="store_true")
    ap.add_argument("--skip-llm", action="store_true")
    a = ap.parse_args()
    ups = [u for u in a.ups.split(",") if u]
    log(f"手动补跑: {ups} 各 {a.per_up} 条, 自 {a.frm} 起(新→旧), 截止 {a.deadline}")
    if not a.skip_gpu:
        gpu_phase(ups, a.per_up, a.frm, a.deadline)
    if not a.skip_llm:
        llm_phase(ups, a.per_up, a.deadline)
    log("ALL_DONE")


if __name__ == "__main__":
    main()
