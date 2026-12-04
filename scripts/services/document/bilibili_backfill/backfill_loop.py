# -*- coding: utf-8 -*-

"""backfill_loop.py — B站历史补跑循环版(10/14 用户令: 三 UP 轮流倒序补, 按时间窗跑, 窗口外自动停)



和 manual_backfill.py 的区别: 那个是"三 UP 各补 N 条, 先 GPU 全跑完再写 md"; 这个是长时间循环:

  GPU 线(主线程): 桃哥 → 趋势天哥 → 卢本圆 → 桃哥 → … 每次只补 1 条(经 sys_job 140 runOnce, 等任务结束再下一个)

  LLM 线(后台线程): 某 UP 的 GPU 一结束就把它排进队列, 串行跑 backfill_bilibili.py --llm-batch(写 md+distill, 同一时刻只 1 个 claude)

  两条线并行=流水线, GPU 处理下一条时 LLM 在写上一条

时间窗: --gpu-until HH:MM 之后不再开新的 GPU 任务; --llm-until HH:MM 之后不再开新的 claude 会话; 都到点且手上活做完就退出

暂停: 存在 scripts/PAUSE 文件时不开新任务(GPU 暂停协议), 删掉就继续

10/14 加: --llm-blackout 07:30-08:45 这段不开新 claude 会话(0915 链在读导师画像/规则, distill 改它们会让 F 的画像目录失配);

  每次 distill 后增量重建该 UP 的画像目录(gen_profile_index, 只标改过的节); 启动时先等上一个补跑任务(Java 侧)做完再接手

用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/document/bilibili_backfill/backfill_loop.py --gpu-until 06:30 --llm-until 07:20

日志: scripts/services/document/bilibili_backfill/logs/backfill_loop_<日期>.log

"""

import argparse, datetime as dt, queue, subprocess, sys, threading, time

from pathlib import Path



HERE = Path(__file__).resolve().parent

ROOT = HERE.parents[3]   # 11/24 修复: HERE=目录(services/document/bilibili_backfill) → parents[3]=项目根; 原 [4] 指到 dev

sys.path.insert(0, str(HERE))

import manual_backfill as mb   # noqa: E402  复用 db()/post()/接口调用口径



PY = str(ROOT / "scripts" / ".venv" / "Scripts" / "python.exe")

sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))

import mentors  # noqa: E402  10/17 二B-4: 导师登记表

UPS = mentors.ids("UP")

PAUSE = ROOT / "scripts" / "PAUSE"

BATCH_DAYS = 5   # 10/15 用户令: 别一天一个 claude -p——同一 UP 攒满 5 天才开 1 个会话串行写 md+distill(批大小=原设计默认值); 画像目录随每批更新一次

STOP = HERE / "STOP_LOOP"   # 10/14: 存在=本循环收工(不开新 GPU/新 claude, 手上的做完退出); 额度守卫 usage_guard.py 超线时自动建

LOG = HERE / "logs" / f"backfill_loop_{dt.date.today():%m%d}.log"

NOWIN = 0x08000000





def log(msg):

    line = f"[{dt.datetime.now():%m-%d %H:%M:%S}] {msg}"

    print(line, flush=True)

    LOG.parent.mkdir(exist_ok=True)

    with LOG.open("a", encoding="utf-8") as f:

        f.write(line + "\n")





_DEADLINE = {}





def before(hhmm):

    """10/15 修: 原先按当天 HH:MM 比字符串, 傍晚起跑 --gpu-until 06:30 立即判"已过"(16:42 起跑空转退出);

    改为首次调用时定死截止时刻——已过的 HH:MM 视为次日"""

    if hhmm not in _DEADLINE:

        now = dt.datetime.now()

        t = dt.datetime.combine(now.date(), dt.time.fromisoformat(hhmm))

        _DEADLINE[hhmm] = t if t > now else t + dt.timedelta(days=1)

    return dt.datetime.now() < _DEADLINE[hhmm]





def in_blackout(span):

    if not span:

        return False

    a, b = span.split("-")

    return a <= dt.datetime.now().strftime("%H:%M") < b





def wait_backfill_idle():

    """接手前: 等 Java 侧正在下载/处理的补跑视频做完(防同时 runOnce 两个)。

    10/14 修: 最多等 20 分钟——Java 侧中断留下的 PROCESSING 残留要 90 分钟才被 reclaimStale 回收, 死等=整夜空转"""

    t0 = time.time()

    while time.time() - t0 < 1200:

        conn = mb.db(); cur = conn.cursor()

        cur.execute("select count(*) from bilibili_video where origin='BACKFILL' and step in ('NEW','DOWNLOADING','DOWNLOADED','PROCESSING')")

        n = cur.fetchone()[0]; conn.close()

        if not n:

            return

        log(f"等上一个补跑任务做完(还有 {n} 条在下载/处理)…")

        time.sleep(60)

    log("等满 20 分钟仍有残留(多半是中断遗留), 不再等, 直接接手")





def same_day_left(up):

    """10/14: 刚补完的那条视频, 同一天该 UP 还有没处理的视频吗? 有=先别写 md(否则那天 md 只含部分视频, 之后因已合成不会重写)。

    返回 (日期, 剩余条数)"""

    import json as _j

    cfg = _j.loads((HERE / "ups.json").read_text(encoding="utf-8"))[up]

    conn = mb.db(); cur = conn.cursor()

    cur.execute("select bvid, publish_time from bilibili_video where origin='BACKFILL' and author_mid=%s "

                "order by update_time desc limit 1", (cfg["mid"],))

    row = cur.fetchone()

    if not row:

        conn.close(); return None, 0

    day, me = row[1].date(), row[0]

    cur.execute("select bvid from bilibili_video where author_mid=%s and step in ('VISION_DONE','SUMMARIZED','DISTILLED')", (cfg["mid"],))

    done = {r[0] for r in cur.fetchall()}

    conn.close()

    idx = _j.loads((HERE / cfg["index"]).read_text(encoding="utf-8"))

    vids = idx.values() if isinstance(idx, dict) else idx

    left = [v.get("bvid") for v in vids if v.get("pubdate")

            and dt.datetime.fromtimestamp(int(v["pubdate"])).date() == day and v.get("bvid") not in done

            and v.get("bvid") != me]   # 10/14 修: 刚补完的这条自己不算(其 step 回写晚于任务日志, 曾被误数成"还有 1 条", 致天哥连补 28 条不写 md、另两位饿死)

    return day, len(left)





def gpu_one(up, frm):

    """补 1 条: 改任务 140 参数 → runOnce → 等日志出现结束行; 返回 (成功?, 摘要)"""

    conn = mb.db(); cur = conn.cursor()

    cur.execute("select job_name, job_group, cron_expression, misfire_policy from sys_job where id=%s", (mb.JOB_ID,))

    name, group, cron, misfire = cur.fetchone()

    param = f"--up {up} --enqueue 1 --from {frm} --process 1"

    mb.post("/update", {"id": mb.JOB_ID, "jobName": name, "jobGroup": group, "jobHandlerName": "bilibiliBackfillHandler",

                        "jobHandlerParam": param, "retryCount": 0, "retryInterval": 0, "cronExpression": cron,

                        "misfirePolicy": misfire, "status": 0})

    before_id = mb.last_log_id(cur)

    mb.post(f"/runOnce?id={mb.JOB_ID}")

    t0 = time.time()

    while time.time() - t0 < 75 * 60:   # 10/15: 原 3 小时; 应用重启会让 runOnce 永远不写日志(22:04 重启后空等 80 分钟), 单条正常 13~16 分钟

        time.sleep(30)

        cur.execute("select status, left(job_message,240) from sys_job_log where job_handler_name='bilibiliBackfillHandler' "

                    "and id>%s order by id limit 1", (before_id,))

        row = cur.fetchone()

        if row:

            conn.close()

            return row[0] == 0, f"{(time.time() - t0) / 60:.0f}min | {row[1]}"

    conn.close()

    return False, "75 分钟未结束(任务卡住或应用重启过), 跳过本条"





def daily_busy():

    """10/16 用户令"补跑可以并行, 但优先保障日常链路": ①日常 B站视频(origin=DAILY)还在下载/转写=GPU 让路(卢本圆 08:00 前后的盘中稿要赶在开盘前出转写)

    ②check md(日常写 md/蒸馏)正在跑=LLM 让路。返回让路原因, 空串=不忙"""

    try:

        conn = mb.db(); cur = conn.cursor()

        cur.execute("select count(*) from bilibili_video where origin='DAILY' and step in ('NEW','DOWNLOADING','DOWNLOADED','PROCESSING')")

        n = cur.fetchone()[0]; conn.close()

        if n:

            return f"日常视频 {n} 条在下载/转写"

    except Exception:  # noqa: BLE001

        pass

    return ""





def checkmd_running():

    try:

        import psutil

        return any("check_md_daily.py" in " ".join(p.info["cmdline"] or []) for p in psutil.process_iter(["cmdline"]))

    except Exception:  # noqa: BLE001

        return False





def llm_worker(q, llm_until, stop, blackout=None):

    while not (stop.is_set() and q.empty()):

        try:

            up = q.get(timeout=20)

        except queue.Empty:

            continue

        if not before(llm_until) or STOP.exists():

            log(f"LLM 线: 已过 {llm_until}, {up} 的写 md+distill 留给晚上 check md / 下次")

            continue

        while PAUSE.exists() or in_blackout(blackout) or checkmd_running():   # 10/16: check md(日常链路)在跑时不开补跑会话

            time.sleep(60)

        lf = HERE / "logs" / f"loop_llm_{dt.datetime.now():%m%d_%H%M}_{up}.log"

        log(f"LLM 线: {up} 写 md+distill 开始")

        with lf.open("w", encoding="utf-8") as fh:

            r = subprocess.run([PY, "-X", "utf8", str(HERE / "backfill_bilibili.py"), "--up", up, "--llm-batch", "--batch-size", str(BATCH_DAYS)],

                               cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, creationflags=NOWIN)

        tail = [l for l in lf.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()][-1:]

        log(f"LLM 线: {up} exit={r.returncode} | {' '.join(tail)[:160]}")

        g = subprocess.run([PY, "-X", "utf8", str(ROOT / "scripts" / "services" / "document" / "md" / "gen_profile_index.py"), "--skill", up],

                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)

        log(f"LLM 线: {up} 画像目录增量更新 exit={g.returncode}")





def main():

    ap = argparse.ArgumentParser()

    ap.add_argument("--gpu-until", required=True)

    ap.add_argument("--llm-until", required=True)

    ap.add_argument("--from", dest="frm", default="2025-01-07")

    ap.add_argument("--llm-blackout", default="07:55-09:20", help="这段时间不开新 claude 会话(0915 链窗口; 10/17 起链 08:05 开跑)")

    ap.add_argument("--max-per-up", type=int, default=0, help="每个 UP 最多补多少条视频(写好 md+distill 才算), 到数该 UP 不再轮到(10/14 用户定 100, 0=不限)")

    ap.add_argument("--already", default="", help="本次之前已补的条数, 如 taoge=2(计入上限)")

    ap.add_argument("--ups", default=",".join(UPS), help="只补这些 UP(逗号分隔, 按此顺序轮转); 10/15 加: 先单清天哥欠账用 --ups qushitiange")

    a = ap.parse_args()

    UPS[:] = [x.strip() for x in a.ups.split(",") if x.strip()]

    log(f"===== 循环补跑开始: GPU 到 {a.gpu_until} / LLM 到 {a.llm_until}, 顺序 {'→'.join(UPS)} 循环, 倒序补到 {a.frm} =====")

    q, stop = queue.Queue(), threading.Event()

    t = threading.Thread(target=llm_worker, args=(q, a.llm_until, stop, a.llm_blackout), daemon=False)

    t.start()

    wait_backfill_idle()

    for u in UPS:          # 接手时先把可能遗留的写 md/distill 欠账清一遍

        q.put(u)

    done, empty, i = {u: 0 for u in UPS}, set(), 0

    pending = {}   # 各 UP 已 GPU 完成、还没排进写 md 批次的天数

    try:

        for kv in filter(None, a.already.split(",")):

            k, v = kv.split("="); done[k.strip()] = int(v)

        while before(a.gpu_until) and len(empty) < len(UPS) and not STOP.exists():

            up = UPS[i % len(UPS)]; i += 1

            if up in empty:

                continue

            if a.max_per_up and done[up] >= a.max_per_up:

                empty.add(up); log(f"GPU 线: {up} 已补满 {a.max_per_up} 条, 不再轮到它")

                continue

            while PAUSE.exists():

                log("检测到 scripts/PAUSE, 暂停中…"); time.sleep(120)

            while (busy := daily_busy()):   # 10/16: 日常视频优先占 GPU

                log(f"GPU 线: {busy}, 补跑让路 3 分钟"); time.sleep(180)

            ok, info = gpu_one(up, a.frm)

            log(f"GPU 线: {up} {'✓' if ok else '✗'} {info}")

            if ok and "插 NEW 0 条" in info:

                empty.add(up); log(f"GPU 线: {up} 已补到 {a.frm}, 不再轮到它")

                continue

            if ok and ("显存不足" in info or "处理成功 0/" in info):

                # 10/15 修: 下载成功但显存不够没转写(17:12~17:15 天哥 7 条只下载未处理)也被记成"补了 1 条", 10 条额度被空占

                log(f"GPU 线: {up} 这次只下载未处理(显存不足/处理 0), 不计数, 2 分钟后再轮到它")

                i -= 1

                time.sleep(120)

                continue

            if ok:

                done[up] += 1

                try:

                    day, left = same_day_left(up)

                except Exception as e:  # noqa: BLE001  查不了就按"齐了"处理(最坏=那天 md 少一条, 由对账任务发现)

                    day, left = None, 0

                    log(f"GPU 线: 同日剩余检查失败({e}), 直接写 md")

                if left:

                    log(f"GPU 线: {up} {day} 还有 {left} 条同日视频没处理, 先补完再写 md(下一轮继续补 {up})")

                    i -= 1          # 下一轮还轮到这个 UP

                else:

                    pending[up] = pending.get(up, 0) + 1

                    if pending[up] >= BATCH_DAYS:   # 攒满一批才排队(1 个会话处理整批)

                        q.put(up); pending[up] = 0

                    if a.max_per_up:

                        log(f"GPU 线: {up} 已补 {done[up]}/{a.max_per_up} 条")

            else:

                time.sleep(60)

    finally:

        log(f"GPU 线结束: 本轮各补 {done}; 等 LLM 线做完手上的…")

        for u, k in pending.items():   # 收尾: 不满一批的余数也排一次

            if k:

                q.put(u)

        stop.set(); t.join()

        log("===== 循环补跑结束 =====")





if __name__ == "__main__":

    if hasattr(sys.stdout, "reconfigure"):

        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    main()

