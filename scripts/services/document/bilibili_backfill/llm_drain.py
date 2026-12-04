# -*- coding: utf-8 -*-

"""llm_drain.py — B站补跑"只清 LLM 积压"(10/16 用户令: 补跑写 md 照常, 积压的优先做, 不再用 GPU)

已转写完(VISION_DONE/SUMMARIZED)但还没写 md/蒸馏的视频, 三 UP 轮流各开一批(backfill_bilibili.py --llm-batch, 5 天一批=1 个会话),

每批后增量更新该 UP 画像目录; 积压多的 UP 先做。让路规则: check md(日常链路)在跑时等; --blackout 时段不开新会话(0915 链窗口)。

到 --until 或三 UP 都清空就退出; 存在 scripts/services/document/bilibili_backfill/STOP_LOOP 也退出。

用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/document/bilibili_backfill/llm_drain.py --until 07:50 [--blackout 07:55-09:20]

日志: scripts/services/document/bilibili_backfill/logs/backfill_loop_<日期>.log(与 backfill_loop 同文件)

"""

import argparse, subprocess, sys, time

from pathlib import Path



HERE = Path(__file__).resolve().parent

ROOT = HERE.parents[3]   # 11/24 修复: HERE=目录 → parents[3]=项目根

sys.path.insert(0, str(HERE))

import backfill_loop as bl   # noqa: E402  复用 log/before/in_blackout/checkmd_running/PY/BATCH_DAYS/STOP/NOWIN

import manual_backfill as mb   # noqa: E402



MID = {"taoge": "625315686", "qushitiange": "1372241958", "lubenyuan": "550494308"}





def backlog():

    conn = mb.db(); cur = conn.cursor()

    cur.execute("select author_mid, count(*) from bilibili_video where step in ('VISION_DONE','SUMMARIZED') group by author_mid")

    n = {m: c for m, c in cur.fetchall()}; conn.close()

    return {u: n.get(m, 0) for u, m in MID.items()}





def main():

    ap = argparse.ArgumentParser()

    ap.add_argument("--until", required=True)

    ap.add_argument("--blackout", default="07:55-09:20")

    a = ap.parse_args()

    bl.log(f"===== LLM 积压清理开始(不跑 GPU): 到 {a.until}, 停跑窗 {a.blackout}; 积压 {backlog()} =====")

    stuck = {}

    while bl.before(a.until) and not bl.STOP.exists():

        b = {u: n for u, n in backlog().items() if n and stuck.get(u, 0) < 2}

        if not b:

            bl.log("LLM 积压已清空(或剩余的连续 2 批无进展), 退出"); break

        while bl.in_blackout(a.blackout) or bl.checkmd_running():

            time.sleep(60)

        up = max(b, key=b.get)   # 积压多的先做

        lf = HERE / "logs" / f"loop_llm_{time.strftime('%m%d_%H%M')}_{up}.log"

        bl.log(f"LLM 线: {up} 写 md+distill 开始(积压 {b[up]} 条)")

        with lf.open("w", encoding="utf-8") as fh:

            r = subprocess.run([bl.PY, "-X", "utf8", str(HERE / "backfill_bilibili.py"), "--up", up, "--llm-batch", "--batch-size", str(bl.BATCH_DAYS)],

                               cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, creationflags=bl.NOWIN)

        tail = [l for l in lf.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()][-1:]

        bl.log(f"LLM 线: {up} exit={r.returncode} | {' '.join(tail)[:160]}")

        g = subprocess.run([bl.PY, "-X", "utf8", str(ROOT / "scripts" / "services" / "document" / "md" / "gen_profile_index.py"), "--skill", up],

                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=bl.NOWIN)

        bl.log(f"LLM 线: {up} 画像目录增量更新 exit={g.returncode}")

        after = backlog().get(up, 0)

        stuck[up] = stuck.get(up, 0) + 1 if after >= b[up] else 0   # 一批下来积压没减=卡住, 连续 2 次就不再轮到它

    bl.log(f"===== LLM 积压清理结束; 剩余 {backlog()} =====")





if __name__ == "__main__":

    if hasattr(sys.stdout, "reconfigure"):

        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    main()

