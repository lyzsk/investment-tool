# B站 UP 视频历史回填引擎(2026-09-27 桃哥线新建; 10/7 多UP化更名 backfill_bilibili.py, 旧目录名 10/7 晚已正名 scripts/services/document/bilibili_backfill/)

# 业务: 把 2025-01-07 以来的 UP 历史视频(--up taoge/qushitiange/lubenyuan)批量补齐成结果产物

#       (txt 纠错逐字稿 + vision.json 页面行为真值), 供后续 Claude 批量会话回写 md。

# 数据流: backfill_bilibili/index.json(待办源) - results 扫描(已完成) = 待办

#         → 逐条: 时间窗守卫 → GPU 守卫 → node 下载 → process_video.py 全阶段 → state 记账

# 判真: results 产物是唯一事实(<bvid>.txt 存在 且 vision.json 含 pages 段 = 完成);

#       state.json 只是加速账本(记 fail 次数防无限重试 + 原料来源 复用/新下), 崩溃重跑以扫描为准。

# 队列优先级(2026-09-27 用户拍板): md/ 已写 #### 股市 - 桃哥复盘 小节的 229 个日期对应的视频排最前(语料价值最高)。

# 原料复用(2026-09-27 用户拍板; 10/2 迁至本目录 reuse/): 下载前先查 reuse/{,audio,video} 残留的老 m4a/mp4/json,

#       存在则硬链(失败退复制)到约定路径, 跳过重新下载, 只在缺料时才调 fetch_bilibili.mjs(10/6 由 fetch_bilibili_taoge.mjs 更名)。

# 与 cron 的冲突规避(本机单卡 4090 24G, 单视频 vision 吃 ~15.4G):

#   1) 时间窗: 工作日 00:30-18:00 / 周末节假日 02:00-10:00 才干活, 其余时间睡觉

#      (cron 在 15:30-23:30 整点半跑增量; 窗口刻意避开晚间高优先级增量 + 白天用户看盘时段)

#   2) GPU 守卫: 每条视频开跑前查 nvidia-smi 显存 >6000MiB 即睡 5 分钟重查, 直到空闲

#   --asr-only 快速通道: 只下载+asr,correct(whisper CPU int8 不占显存, 见 process_video.py stage_asr),

#      故跳过 GPU 守卫, 可与 cron 的 vision 并行——这正是它的设计目的(用户要补全历史逐字稿语料)。

# 用法(scripts/.venv/Scripts/python.exe, cwd 任意):

#   python scripts/services/document/bilibili_backfill/backfill_bilibili.py --dry-run          # 只打印待办清单和估计时长

#   python scripts/services/document/bilibili_backfill/backfill_bilibili.py                    # 长期挂机: 窗口内工作, 窗口外睡觉

#   python scripts/services/document/bilibili_backfill/backfill_bilibili.py --max 5            # 本次最多处理 5 条(调试)

#   python scripts/services/document/bilibili_backfill/backfill_bilibili.py --asr-only         # 快速通道: 只要逐字稿

#   python scripts/services/document/bilibili_backfill/backfill_bilibili.py --bvid BVxxxx --ignore-window   # 指定单条/跳过时间窗(调试)

import argparse

import datetime as dt

import json

import os

import random

import re

import shutil

import subprocess

import sys

import time

from pathlib import Path



sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts" / "utils" / "lib"))   # 11/10 修复: 原 parents[4]/utils 缺 scripts 层

from claude_call import call as claude_call, LEAN_ARGS  # noqa: E402  10/12 §5.3: claude -p 统一走公共模块(stdin/json 信封/哨兵/成本账本)



sys.stdout.reconfigure(encoding="utf-8")

sys.stderr.reconfigure(encoding="utf-8")



SCRIPT_DIR = Path(__file__).resolve().parent          # scripts/services/document/bilibili_backfill/(2026-10-02 迁入, 桃哥追溯整合)

ROOT = SCRIPT_DIR.parents[3]                       # 项目根（11/10 修复：原来 parents[4] 指向 dev/ 上一级，导致 inv-common 找不到、节假日降级）

SCRIPTS = SCRIPT_DIR.parents[2]                       # scripts/ (bilibili_backfill→document→services→scripts)



# ---------- 多UP化(2026-10-07 用户令: backfill_qushitiange/backfill_lubenyuan) ----------

# 引擎不变, --up 切换 UP 配置(ups.json); 桃哥=缺省且 index/state 文件名保持旧名(兼容在跑账本)。

UPS = json.loads((SCRIPT_DIR / "ups.json").read_text(encoding="utf-8"))





def apply_up(up_id: str):

    """重挂全局: 路径/小节锚/幂等标记/skill 目录。main() 按 --up 调用后全部函数生效。"""

    global UP, MID, INDEX_NEW, INDEX_OLD, STATE_FILE, RESULTS, DOWNLOADS, MD_NEW_MARKER, SECTION, SKILL_DIR, SECTION_RE, DISTILL_STATE

    if up_id not in UPS:

        sys.exit(f"未知 up: {up_id} (见 scripts/services/document/bilibili_backfill/ups.json)")

    UP = up_id

    cfg = UPS[up_id]

    MID = cfg["mid"]

    INDEX_NEW = SCRIPT_DIR / cfg["index"]

    INDEX_OLD = SCRIPT_DIR / ("reuse/index.json" if up_id == "taoge" else f"seeds_{up_id}.json")

    STATE_FILE = SCRIPT_DIR / cfg["state"]

    # 10/7 晚修: distill 账本 UP 隔离——原共用桃哥 distill_state.json(93 天日历), 卢本圆 E 段查账"每天都被蒸馏过"→0 天必跳, persona 只剩 2 行冷启动

    DISTILL_STATE = SCRIPT_DIR / (cfg.get("distill_state") or "distill_state.json")

    RESULTS = ROOT / "results" / "bilibili" / MID

    DOWNLOADS = ROOT / "downloads" / "bilibili" / MID

    SECTION = cfg["section"]

    SKILL_DIR = cfg["skill_dir"]

    try:

        MD_NEW_MARKER = cfg["md_new_marker"]

    except KeyError:

        sys.exit(f"ups.json[{up_id}] 缺 md_new_marker")

    # 小节匹配正则: "#### 股市 - 桃哥复盘" → r"####\s*股市\s*-\s*桃哥复盘"(空格弹性, 同旧硬编码口径)

    SECTION_RE = re.compile(r"\s*".join(re.escape(p) for p in SECTION.split() if p))





apply_up("taoge")  # 模块级缺省(向后兼容 import)



LOG_FILE = SCRIPT_DIR / "backfill.log"

FETCH_JS = SCRIPTS / "services" / "document" / "bilibili" / "fetch_bilibili.mjs"  # 10/6 由 fetch_bilibili_taoge.mjs 更名(旧名已是死路径, 10/7 修)

PROCESS_PY = SCRIPTS / "services" / "document" / "bilibili" / "process_video.py"  # 10/2 域目录化

VENV_PY = SCRIPT_DIR.parents[2] / ".venv" / "Scripts" / "python.exe"   # 11/10 修复: 原 SCRIPTS/.venv 指向 document/.venv(不存在), 应为 scripts/.venv

HOLIDAY_DIR = ROOT / "inv-common" / "src" / "main" / "resources" / "holiday"

# 老原料复用源(2026-09-27 用户拍板; 10/2 自 plan-a/downloads 迁入): 老管线残留的 m4a/mp4/json, 下前先查这里, 省一轮 B站请求

# 实测(9/27): audio/ 下 261 个 m4a, video/ 下 58 个 mp4, 根目录散置 6 个 m4a+json

REUSE_DIRS = [SCRIPT_DIR / "reuse",

              SCRIPT_DIR / "reuse" / "audio",

              SCRIPT_DIR / "reuse" / "downloads"]

REUSE_MP4_DIR = SCRIPT_DIR / "reuse" / "video"  # mp4 集中在这, 也并入通用扫描

# 优先级源(2026-09-27 用户拍板): md/ 下已写 #### 股市 - 桃哥复盘 小节的 229 个日期, md 已有但 results 原料全缺,

# 语料价值最高, 对应视频排待办最前

STOCKS_PRIORITY_GLOBS = ["2025S3", "2025S4", "2026S1", "2026S2", "2026S3"]



CUTOFF = dt.datetime(2025, 1, 7).timestamp()  # 格式化 md 从 2025-01-07 开始, 之前的不回填

LOCAL_CORRECT = False  # --local-correct 开(main 里置 True): 视频管道追加 14B 谐音纠错 L4

LEAN_TOOLS = LEAN_ARGS + ["--tools", "Read,Write,Edit,Grep,Glob,Bash"]   # 10/15 A13①: 精简参数+工具白名单(首轮写缓存 47k→18k)

WINDOW_WAITS = 100  # 额度窗口顺延次数上限(claude_call 每次等 45min 或切 key; 原语义=顺延不跳过, 给足)

GPU_BUSY_MIB = 6000      # 单视频 vision 吃 ~15.4G, 卡上已有 >6G 必然是 cron/别的任务, 撞上去双杀

GPU_POLL_SEC = 300       # GPU 忙时睡 5 分钟重查

MAX_RETRY = 3            # 同一 bvid 失败 3 次沉底不再试(人工看沉底清单)

PROC_TIMEOUT = 3600      # 单视频 60min 超时强杀(正常 15-20min, 长视频留 3 倍余量)

EST_MIN_FULL = 18        # dry-run 估时: 全阶段单条 ~18min

EST_MIN_ASR = 3          # asr-only 单条 ~3min(CPU whisper small)



# results→md 自动合成(2026-09-27 用户拍板"跑完某一天的 results 就调用自己去总结写回 md"):

# 单条产物落地后, headless claude -p 按 skill 的 sum 工作流整小节覆盖写 md(10/7 起 sum/distill 合并进各 skill 的 workflows/)。

# 口径锚点(2026-09-29 用户修订): 格式/口径永远以 skills/<skill>/workflows/sum.md 最新版 +

# 最新一期已合成 md 的小节为准(总结方式更新最先体现在最新日期), 脚本不硬编码模板日期;

# headless claude 每次重新读 SKILL.md, 故口径更新零脚本改动。

# 跳过规则: 最新一期已合成 md(格式样板本身, latest_synth_date() 动态判定, 永不覆盖)。

#   (2026-09-18 原手工精修稿已于 9/27 用户指令覆盖, 备份 md_backup_2026-09-18_before.md, 现按普通日期处理;

#    2026-09-24 原定稿样板自 9/29 锚点改版后不再特保, 同样可被重合成)

#   (replay 窗口 2026-06-29~09-24 冻结令 9/27 深夜解除, 世界线已封存; 注意——窗口内 md 改写为

#    新格式后 #### 解读 小节消失, 未来重跑 A 组需 planner 适配新格式)

STOCKS = ROOT / "md"

# MD_NEW_MARKER 由 apply_up() 按 ups.json 挂(桃哥=**持仓逆向; 新 UP=sum 工作流的视频链接行标记)。

# 幂等守卫用; skill 口径更新后的全量重跑走 --md-force 无视该守卫(9/29 用户立法); distill 就绪闸同标

MD_TIMEOUT = 900         # headless 合成单条上限 15min(读 txt+vision.json+写 md)





# ---------- 日志: stdout + backfill.log 双写 ----------

def log(msg: str):

    line = f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"

    print(line, flush=True)

    try:

        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

        with open(LOG_FILE, "a", encoding="utf-8") as f:

            f.write(line + "\n")

    except OSError:

        pass  # 日志写失败不致命





def sleep_interruptible(sec: float):

    """长睡切成 30s 小段, Ctrl-C 能及时响应(挂机脚本, 手动干预是常态)"""

    end = time.time() + sec

    while time.time() < end:

        time.sleep(min(30, end - time.time()))





# ---------- 节假日: fetch_holidays_cn.py 产物 {date: isOffDay}; 找不到只按周末判断 ----------

def load_holidays():

    off = {}

    if HOLIDAY_DIR.exists():

        for p in HOLIDAY_DIR.glob("*.json"):

            try:

                off.update(json.loads(p.read_text(encoding="utf-8")))

            except (OSError, json.JSONDecodeError) as e:

                log(f"节假日文件读取失败 {p.name}: {e} (忽略该文件)")

    if not off:

        log("未找到节假日 json (inv-common/.../holiday/), 降级为只按周末判断")

    return off





def is_off_day(d: dt.date, holidays: dict) -> bool:

    """holiday-cn 的 isOffDay 已含调班(周末上班=false 也有记录), 查不到才退化为周末判断"""

    key = d.isoformat()

    if key in holidays:

        return bool(holidays[key])

    return d.weekday() >= 5





def in_window(now: dt.datetime, holidays: dict) -> bool:

    """工作日 00:30-18:00; 周末/节假日 02:00-10:00 (避开 cron 晚间增量 + 用户白天看盘)"""

    t = now.time()

    if is_off_day(now.date(), holidays):

        return dt.time(2, 0) <= t < dt.time(10, 0)

    return dt.time(0, 30) <= t < dt.time(18, 0)





def wait_window(holidays: dict):

    """睡到下一个窗口起点; 已在内则直接返回"""

    while True:

        now = dt.datetime.now()

        if in_window(now, holidays):

            return

        # 计算下一个窗口起点: 今天剩余窗口 + 未来 8 天逐天试(调班日窗口类型以当天为准)

        candidates = []

        for delta in range(0, 8):

            d = now.date() + dt.timedelta(days=delta)

            start = dt.time(2, 0) if is_off_day(d, holidays) else dt.time(0, 30)

            ts = dt.datetime.combine(d, start)

            if ts > now:

                candidates.append(ts)

        nxt = min(candidates)

        log(f"不在时间窗, 睡到 {nxt.strftime('%Y-%m-%d %H:%M')} ({'休' if is_off_day(nxt.date(), holidays) else '工'})")

        sleep_interruptible((nxt - now).total_seconds())





# ---------- GPU 守卫: >6000MiB = 有任务在用卡, 睡 5 分钟重查 ----------

def gpu_used_mib():

    try:

        r = subprocess.run(

            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],

            capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        if r.returncode == 0:

            return int(r.stdout.strip().splitlines()[0].strip())

    except (OSError, ValueError, subprocess.TimeoutExpired) as e:

        log(f"nvidia-smi 查询失败: {e} (按空闲处理, 谨慎起见不阻塞)")

    return 0  # 查询失败按空闲: nvidia-smi 挂了通常卡也没活; 且 process_video 自身会暴露冲突





def wait_gpu():

    while True:

        used = gpu_used_mib()

        if used <= GPU_BUSY_MIB:

            log(f"GPU 空闲 ({used}MiB), 开跑")

            return

        log(f"GPU 忙 ({used}MiB > {GPU_BUSY_MIB}MiB), 睡 {GPU_POLL_SEC}s 重查")

        sleep_interruptible(GPU_POLL_SEC)





# ---------- 索引: 新 index.json 为主, 旧 reuse/index.json merge 兜底 ----------

def load_index():

    videos = {}

    if INDEX_NEW.exists():

        arr = json.loads(INDEX_NEW.read_text(encoding="utf-8"))

        for v in arr:

            videos[v["bvid"]] = v

        log(f"索引: {INDEX_NEW.name} {len(arr)} 条")

    else:

        log(f"未找到 {INDEX_NEW} (先跑 node scripts/services/document/bilibili_backfill/backfill_taoge_index.mjs 刷新索引)")

    if INDEX_OLD.exists():

        old = json.loads(INDEX_OLD.read_text(encoding="utf-8"))

        added = 0

        for bvid, v in old.items():

            if bvid not in videos:

                videos[bvid] = {"bvid": bvid, "title": v.get("title"),

                                "pubdate": v.get("pubdate"), "cid": None,

                                "duration": v.get("duration")}

                added += 1

        log(f"merge 旧索引兜底: +{added} 条 (合计 {len(videos)})")

    if not videos:

        sys.exit("索引为空: 先跑 node scripts/services/document/bilibili_backfill/backfill_taoge_index.mjs")

    out = [v for v in videos.values() if v.get("pubdate") and v["pubdate"] >= CUTOFF]

    out.sort(key=lambda v: v["pubdate"], reverse=True)  # 最新优先(9/28 用户定): 新 skill 口径的总结/沉淀先覆盖近期, 临时能用上; 远月慢慢补

    return out





# ---------- 完成判据: results 产物是唯一事实 ----------

def scan_done():

    """扫 results/bilibili/<mid>/<yyyy.MM.dd>/ 下产物:

    asr_done = <bvid>.txt 存在且非空; full_done = asr_done 且 vision.json 含 vlm(或老格式 pages)段

    (10/2 事故: 旧判据认 ocr 段, 而 VLM 在 ocr 落盘后崩溃 → 201 个半成品被误判已完成,

    todo=0 空转; 成功样本四键齐全 {bvid,ocr,vlm,pages}, 判据必须认 vlm/pages)"""

    asr_done, full_done = set(), set()

    if not RESULTS.exists():

        return asr_done, full_done

    for txt in RESULTS.glob("*/*.txt"):

        stem = txt.name[:-4]  # 去 .txt; 注意排除 .raw.txt/.correct.log 靠 glob 模式天然做不到, 下面过滤

        if txt.name.endswith((".raw.txt", ".correct.log")) or not stem.startswith("BV"):

            continue

        if txt.stat().st_size == 0:

            continue

        asr_done.add(stem)

        vj = txt.with_name(f"{stem}.vision.json")

        if vj.exists():

            try:

                d = json.loads(vj.read_text(encoding="utf-8"))

                if d.get("vlm") or d.get("pages"):  # vlm=现行完成键, pages=老格式兜底; 仅 ocr=VLM 未跑/崩, 算未完成

                    full_done.add(stem)

            except (OSError, json.JSONDecodeError):

                pass  # 半个文件=未完成, 重跑补

    return asr_done, full_done





# ---------- 优先级: md/ 下已写本 UP 小节的日期, 对应视频排待办最前 ----------

def load_priority_dates():

    """stocks 下本 UP 小节非空的日期集合。10/2 模板迁移后所有 md 都有小节头(空骨架),

    判据=小节体非空(到下一个 ##/###/#### 标题前有内容), 不能只看小节名。10/7 多UP化: 正则来自 SECTION"""

    dates = set()

    stocks = ROOT / "md"

    for sub in STOCKS_PRIORITY_GLOBS:

        d = stocks / sub

        if not d.exists():

            continue

        for md in d.glob("*.md"):

            try:

                m = re.search(SECTION_RE.pattern + r"[^\n]*\n+(.+?)\n*(?=^#{2,4} )",

                              md.read_text(encoding="utf-8", errors="ignore"), re.S | re.M)

                if m and m.group(1).strip():

                    dates.add(dt.date.fromisoformat(md.stem))

            except (OSError, ValueError):

                continue

    if not dates:

        log(f"stocks 优先级清单为空(未找到非空 {SECTION} 小节), 全部按时间正序")

    return dates





# ---------- 老原料复用: reuse/ 残留的 m4a/mp4/json, 硬链(失败退复制)到约定路径 ----------

def reuse_raw(bvid: str, dl_dir: Path):

    """返回复用到的扩展名集合。硬链优先(同盘零拷贝), 跨盘/失败退 shutil.copy2"""

    reused = set()

    search_dirs = REUSE_DIRS + [REUSE_MP4_DIR]

    for ext in ("m4a", "mp4", "json"):

        dst = dl_dir / f"{bvid}.{ext}"

        if dst.exists() and dst.stat().st_size > 0:

            continue

        for src_dir in search_dirs:

            src = src_dir / f"{bvid}.{ext}"

            if src.exists() and src.stat().st_size > 0:

                try:

                    os.link(src, dst)

                except OSError:

                    shutil.copy2(src, dst)

                reused.add(ext)

                break

    return reused





# ---------- state 账本(加速用; 真值在 results) ----------

def load_state():

    if STATE_FILE.exists():

        try:

            return json.loads(STATE_FILE.read_text(encoding="utf-8"))

        except (OSError, json.JSONDecodeError):

            log("state.json 损坏, 重置(不影响判真)")

    return {"bvids": {}}





def save_state(state):

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

    tmp = STATE_FILE.with_suffix(".tmp")

    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), "utf-8")

    tmp.replace(STATE_FILE)  # 原子替换, 防挂机中断写半个 json





def mark(state, bvid, status, err=None, source=None):

    e = state["bvids"].setdefault(bvid, {"retries": 0})

    e["status"] = status

    e["ts"] = dt.datetime.now().isoformat(timespec="seconds")

    if source:

        e["source"] = source  # 复用/新下/复用+新下: 原料来源记账(2026-09-27 用户要求)

    if status == "fail":

        e["retries"] = e.get("retries", 0) + 1

        if err:

            e["last_error"] = str(err)[:300]

    elif status == "done":

        e["retries"] = 0

        e.pop("last_error", None)

    save_state(state)





# ---------- 单条处理: 下载(node) → 处理(venv python) ----------

def date_dir(pubdate):

    return dt.datetime.fromtimestamp(pubdate).strftime("%Y.%m.%d")  # 本地时区, 与目录约定一致





def run_cmd(cmd, timeout, tag):

    log(f"run[{tag}]: {' '.join(str(c) for c in cmd)}")

    try:

        r = subprocess.run(cmd, timeout=timeout, cwd=str(ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        return r.returncode == 0, f"exit={r.returncode}"

    except subprocess.TimeoutExpired:

        # subprocess.run 超时会 kill 子进程; ffmpeg 孙进程可能短暂残留, 下一轮 GPU 守卫会拦住冲突

        return False, f"timeout>{timeout}s killed"

    except OSError as e:

        return False, f"oserror: {e}"





# ---------- results→md 自动合成: 单条产物落地后 headless claude -p 调 skill 的 sum 工作流 ----------

def md_path_for(pub_date: str) -> Path:

    """md/<year>S<quarter>/<yyyy-MM-dd>.md; quarter=(月-1)//3+1; 10/12: 周末/节假日发布顺延到下一交易日的 md(同 sum.md 10/7 立法/cls md)"""

    d = md_date_for(pub_date)

    y, m, _ = d.split("-")

    return STOCKS / f"{y}S{(int(m) - 1) // 3 + 1}" / f"{d}.md"





_HOLIDAYS = {}





def is_trading_day(d: dt.date) -> bool:

    """与 Java TradingDayUtils 同源: inv-common/src/main/resources/holiday/<年>.json(true=休市); 缺年份文件=只看周末"""

    y = str(d.year)

    if y not in _HOLIDAYS:

        f = ROOT / "inv-common" / "src" / "main" / "resources" / "holiday" / f"{y}.json"

        _HOLIDAYS[y] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}

    return d.weekday() < 5 and not _HOLIDAYS[y].get(d.isoformat(), False)





def md_date_for(pub_date: str) -> str:

    """发布日 → md 挂载日: 交易日=当天, 非交易日=下一交易日"""

    d = dt.date.fromisoformat(pub_date)

    while not is_trading_day(d):

        d += dt.timedelta(days=1)

    return d.isoformat()





def is_rolled(pub_date: str) -> bool:

    return md_date_for(pub_date) != pub_date





_LATEST_SYNTH = {"date": None, "checked": False}





def latest_synth_date():

    """最新一期有桃哥总结的 md 的日期 = 格式样板, 永不覆盖(锚点动态化, 2026-09-29 用户定)。

    判据="#### 股市 - 桃哥复盘" 小节且含视频链接: cls 管线会预建次日 md 带空的 #### 股市 - 桃哥复盘 占位头,

    只看小节名会把占位误判为已合成(2026-09-30 凌晨实测: 9/30 占位导致 9/29 样板未被跳过)"""

    if _LATEST_SYNTH["checked"]:

        return _LATEST_SYNTH["date"]

    _LATEST_SYNTH["checked"] = True

    cands = []

    for md in STOCKS.glob("*/*.md"):

        try:

            dt.date.fromisoformat(md.stem)

        except ValueError:

            continue

        cands.append(md)

    for md in sorted(cands, key=lambda p: p.stem, reverse=True):

        try:

            content = md.read_text(encoding="utf-8", errors="ignore")

            # 10/7 多UP化: 链接判据收进本 UP 小节内(多 UP 共存一 md 时, 别家小节的链接不算本家已合成)

            m = re.search(SECTION_RE.pattern + r"[^\n]*\n(.*?)(?=^#{2,4} )", content, re.S | re.M)

            if m and "bilibili.com/video/BV" in m.group(1):

                _LATEST_SYNTH["date"] = md.stem

                return md.stem

        except OSError:

            continue

    return None





def section_text_of(md: Path) -> str:

    """本 UP 小节文本(到下一个 ##/###/#### 前); 无小节/无文件=空串。

    10/7 修: 幂等/就绪判据必须锁小节内——全文级检查会被别家小节的视频链接污染

    (教训: 天哥 15 天欠账被桃哥小节的链接判成"已合成", md 欠账 0 天)。"""

    try:

        content = md.read_text(encoding="utf-8", errors="ignore")

    except OSError:

        return ""

    m = re.search(SECTION_RE.pattern + r"[^\n]*\n(.*?)(?=^#{2,4} )", content, re.S | re.M)

    return m.group(1) if m else ""





def maybe_write_md(v, asr_only, sweep=False, force=False):

    """跑完某一天的 results 就调用 claude 自己总结写回 md(2026-09-27 用户拍板)。

    sweep=True 时带幂等守卫(已是新格式跳过); force=True 无视守卫强制重合成(skill 口径更新后用)。

    失败一律只 log 不阻断回填。"""

    if asr_only:

        return  # 快速通道只有逐字稿, 态2 合成等 vision 补齐后再说(vision 完成的那轮会触发)

    pub_date = dt.datetime.fromtimestamp(v["pubdate"]).strftime("%Y-%m-%d")

    latest = latest_synth_date()

    if latest and pub_date == latest:

        log(f"md 合成跳过 {pub_date}: 最新一期已合成 md(格式样板本身, 不动)")

        return

    if is_rolled(pub_date):

        log(f"md 合成跳过 {pub_date}: 非交易日稿, 顺延并入 {md_date_for(pub_date)} 由 --llm-batch 合并(单条路径会整小节覆盖)")

        return

    md = md_path_for(pub_date)

    if not md.exists():

        log(f"md 合成跳过 {pub_date}: {md} 不存在(非交易日/未预建, 挂载归口不在本脚本)")

        return

    if sweep and not force:

        try:

            if MD_NEW_MARKER in section_text_of(md):

                log(f"md 合成跳过 {pub_date}: 已是新格式(幂等守卫; 口径更新后重跑请加 --md-force)")

                return

        except OSError:

            return

    prompt = (f"调用 skills/{SKILL_DIR} 的 sum 工作流合成 {pub_date} 的视频产物进 md"

              f"(先读 skills/{SKILL_DIR}/SKILL.md 路由到 workflows/sum.md, 口径以其最新版为准; "

              f"锚点=最新一期已合成的 {SECTION} 小节格式)。"

              f"该日期是历史回填日期(results 产物齐但 pendingSummary 无此行), 走批量改写分支: "

              f"原料 results/bilibili/{MID}/{date_dir(v['pubdate'])}/ 的 txt+vision.json, "

              f"整小节覆盖 {md} 的 {SECTION} 小节(骨架不存在则按模板在 ### bilibili 下新建)——"

              f"覆盖前先读旧小节交叉对比(2026-09-29 用户定): "

              f"旧小节里人工补充/纠错且 results 无法复现的信息保留并入新小节并标注来源, 其余以新合成为准; "

              f"不 curl markSummarized。")

    # 权限 skip: hermes 实测教训(其 MEMORY.md 9/27)——headless claude -p 做文件写入会被权限审批卡死到超时;

    # 只跑在本机仓库内、prompt 固定, 风险可控。10/12: 改走 claude_call(原 cmd /c 传 argv 会在首个换行截断 prompt)

    log(f"run[md]: {pub_date}")

    r = claude_call(prompt, tag=f"bili-md:{UP}", permission="skip", timeout=MD_TIMEOUT, max_window_waits=WINDOW_WAITS,

                    expect_files=[md], extra_args=LEAN_TOOLS)

    if r.ok:

        log(f"md 合成完成 {pub_date}")

    else:

        log(f"md 合成失败 {pub_date}: {r.errors} (不阻断回填, 批量会话兜底)")





# ---------- md→taoge-skill 人格沉淀: 串行链第三环(2026-09-28 用户拍板) ----------

# 单 agent 串行: results→md→distill 逐日咬合; 账本幂等断点续跑; 无候选池(全量回顾自行核销); 误判一等公民

DISTILL_STATE = SCRIPT_DIR / "distill_state.json"  # {"done": ["YYYY-MM-DD", ...]}

DISTILL_TIMEOUT = 900

DISTILL_OP_LOCK = SCRIPT_DIR / "distill_op.lock"  # 单次 distill 互斥(main 内联与 sweep 旁路会并发, 9/28)

PAUSE_FILE = SCRIPT_DIR / "PAUSE"  # 存在即全链暂停(2026-09-28 用户定: 随叫随停, 说"暂停"建文件/"继续"删文件)

_LOCK = {"path": None, "held": False}  # 本实例当前持有的锁(让锁/重抢用, 2026-10-01)





def acquire_lock(mode: str) -> bool:

    """pid 锁+tasklist 活体验证: 抢锁成功→True; 同模式有活实例→False(死锁自动清)。

    锁按模式分(main/md-sweep/distill-sweep)——distill-sweep 是架构内的并发旁路(看门狗发起),

    不得被 main 锁误杀(9/28 初版单锁误杀 distill-sweep 的教训); 同模式双开才是事故。"""

    lock = SCRIPT_DIR / f"backfill_instance_{mode}.lock"

    if lock.exists():

        try:

            pid = int(lock.read_text(encoding="utf-8").strip())

        except (ValueError, OSError):

            pid = -1

        alive = False

        if pid > 0:

            try:

                r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

                alive = str(pid) in r.stdout

            except (OSError, subprocess.TimeoutExpired):

                alive = True  # 证据不足保守退出

        if alive:

            return False

        lock.unlink(missing_ok=True)

    lock.write_text(str(os.getpid()), encoding="utf-8")

    _LOCK["path"], _LOCK["held"] = lock, True

    return True





def release_lock():

    if _LOCK["held"] and _LOCK["path"] is not None:

        _LOCK["path"].unlink(missing_ok=True)

        _LOCK["held"] = False





def ensure_single_instance(mode: str = "main"):

    """启动闸: 同模式已有活实例则本实例退出(9/28 立法)"""

    if not acquire_lock(mode):

        print(f"{mode} 已有实例在跑, 本实例退出", flush=True)

        sys.exit(0)

    import atexit

    atexit.register(release_lock)





def wait_pause(mode: str = "main"):

    """暂停闸(10/7 晚分闸修): PAUSE 文件在就原地待命, 每 5min 报一次还活着。

    分闸(用户令, 防 10/7 误伤重演): llm-batch 纯云端只认 PAUSE_llm; 视频/主模式认 PAUSE——

    今晚 hermes 按住视频回填的双 PAUSE 把云端 distill 一并卡死, 28 个 chunk 挂空。

    daemon 待命让锁(2026-10-01 用户定): 暂停期间释放实例锁, 一次性 --bvid 可插跑;

    PAUSE 消失后重新抢锁, 被占(插跑还没完)则等, 拿到锁再继续。"""

    gate = SCRIPT_DIR / "PAUSE_llm" if "llm-batch" in mode else PAUSE_FILE

    n, yielded = 0, False

    while gate.exists():

        if not yielded:

            release_lock()

            log(f"已暂停({'PAUSE_llm' if 'llm-batch' in mode else 'PAUSE'} 文件在), 让出实例锁待命")

            yielded = True

        if n % 10 == 0:

            log("待命中... (删对应 PAUSE 文件即继续)")

        n += 1

        time.sleep(30)

    if yielded:

        m = 0

        while not acquire_lock(mode):

            if m % 10 == 0:

                log(f"PAUSE 已删, 等 {mode} 实例锁(另一实例在跑)...")

            m += 1

            time.sleep(30)

        log(f"已恢复, 重新持有 {mode} 实例锁")





def day_full(pub_date: str) -> bool:

    """该日 results 目录每个 txt 都有 vision(ocr/pages) → 产物齐才可沉淀。

    不齐就等剩余视频(2026-09-28: 防半天多视频只沉淀到部分原料)"""

    d = RESULTS / pub_date.replace("-", ".")

    if not d.is_dir():

        return False

    txts = [f for f in d.glob("BV*.txt")

            if not f.name.endswith((".raw.txt", ".correct.log")) and f.stat().st_size > 0]

    if not txts:

        return False

    for t in txts:

        vj = t.with_name(t.name[:-4] + ".vision.json")

        try:

            j = json.loads(vj.read_text(encoding="utf-8"))

            if not (j.get("ocr") or j.get("pages")):

                return False

        except (OSError, json.JSONDecodeError):

            return False

    return True





def load_distilled() -> set:

    try:

        return set(json.loads(DISTILL_STATE.read_text(encoding="utf-8")).get("done", []))

    except (OSError, json.JSONDecodeError):

        return set()





def load_rolled_pending() -> set:

    """10/12: 顺延稿并入 md 时挂载日已蒸馏过 → 记待蒸馏(只蒸馏顺延块), 否则会漏"""

    try:

        return set(json.loads(DISTILL_STATE.read_text(encoding="utf-8")).get("rolled_pending", []))

    except (OSError, json.JSONDecodeError):

        return set()





def save_distilled(s: set, rolled_pending: set = None):

    rp = load_rolled_pending() if rolled_pending is None else rolled_pending

    rp = {d for d in rp if d not in s}

    DISTILL_STATE.write_text(json.dumps({"done": sorted(s), "rolled_pending": sorted(rp)}, ensure_ascii=False, indent=1),

                             encoding="utf-8", newline="")





def maybe_distill(pub_date: str, distilled: set) -> bool:

    """md 新格式+当日产物齐 → headless claude 调 /taoge-distill 沉淀进 skills/taoge-skill/persona/。

    幂等账本; 仅当 stdout 末行哨兵 DISTILL_OK 才记账; 失败只 log 不阻断。返回 True=本日已沉淀(含此前已记)。"""

    if pub_date in distilled:

        return True

    if is_rolled(pub_date):

        return False  # 顺延稿的蒸馏归 --llm-batch(见 _pending_distill_days)

    md = md_path_for(pub_date)

    try:

        if not md.exists() or MD_NEW_MARKER not in section_text_of(md):

            return False  # md 未就绪(旧格式/不存在), 等 md 钩子/清扫先跑

    except OSError:

        return False

    if not day_full(pub_date):

        log(f"distill 跳过 {pub_date}: 当日产物未齐(等剩余视频)")

        return False

    if DISTILL_OP_LOCK.exists():

        log(f"distill 跳过 {pub_date}: 另一 distill 在进行中(main 与 sweep 互斥锁, 下轮再来)")

        return False

    prompt = (f"调用 skills/{SKILL_DIR} 的 distill 工作流沉淀 {pub_date}"

              f"(先读 skills/{SKILL_DIR}/workflows/distill.md)。"

              f"原料: {md} 的 {SECTION} 小节(信息截止={pub_date}, 禁用晚于该日的知识与文件)。"

              f"按工作流流程先核销 persona/rules.md 的 [待验证] 规则, 再从本日小节提取新规则/案例/语言指纹进 "

              f"skills/{SKILL_DIR}/persona/(rules.md/cases.md/profile.md/language.md), 全带证据锚点。"

              f"无货可沉淀也是正常结果。stdout 末行必须打印 DISTILL_OK {pub_date}。")

    # 与 md 钩子同因权限 skip; 10/12 改走 claude_call: 哨兵在 json 信封 result 里按整行找(额度窗口顺延由模块处理)

    log(f"run[distill]: {pub_date}")

    DISTILL_OP_LOCK.write_text(str(os.getpid()), encoding="utf-8")

    try:

        r = claude_call(prompt, tag=f"bili-distill:{UP}", permission="skip", timeout=DISTILL_TIMEOUT,

                        max_window_waits=WINDOW_WAITS, sentinels=[f"DISTILL_OK {pub_date}"], require_sentinels=True,

                        extra_args=LEAN_TOOLS)

        if r.ok:

            distilled.add(pub_date)

            save_distilled(distilled)

            log(f"distill 完成 {pub_date}")

            return True

        log(f"distill 失败 {pub_date}: {' | '.join(r.errors)[:300]} (不阻断, --distill-sweep 兜底)")

    finally:

        DISTILL_OP_LOCK.unlink(missing_ok=True)

    return False





# ---------- LLM 批量段(2026-10-04 用户拍板): 单会话顺序跑 N 天, 不再每天开一个 claude -p ----------

# 动机: 每个 claude -p 都是全新会话, 系统提示词+SKILL.md+锚点 md 的固定开销(~2-3 万 input token)

# 每天都重付一遍; 单会话分 chunk(默认 5 天)只付一次, 每天哨兵落账, 崩了幂等续跑。

BATCH_SIZE = 5

# 10/12 实锤: claude -p 只返回最后一条回复, 会话中途逐天打印的哨兵全丢(C2 distill 15 天做完却只记 1 天/会话) → 强制最终回复复述

FINAL_RULE = ("最终回复(会话最后一条消息)的开头必须逐行重新列出本会话全部 OK/FAIL 哨兵行(每天一行, 原样格式), "

              "再写总结, 最后一行 BATCH_DONE——中途打印的行驱动器看不到")

BATCH_SLACK = 300  # chunk 超时= N*单条上限+余量





def _pending_md_days(full_done: set, force: bool = False) -> list:

    """md 欠账清单(口径同 --md-sweep 枚举: results 目录为唯一事实)。返回倒序 yyyy-MM-dd。"""

    days = []

    for d in sorted((p for p in RESULTS.glob("*") if p.is_dir()), key=lambda p: p.name, reverse=True):

        try:

            pd = dt.datetime.strptime(d.name, "%Y.%m.%d").strftime("%Y-%m-%d")

        except ValueError:

            continue

        bvids = [f.name[:-4] for f in d.glob("BV*.txt")

                 if not f.name.endswith(".raw.txt") and f.stat().st_size > 0]

        if not any(b in full_done for b in bvids):

            continue

        if dt.datetime.strptime(pd, "%Y-%m-%d").timestamp() < CUTOFF:

            continue   # 10/17: md 从 2025-01-07 起, 更早的结果目录(如 2024.07.15 归档错位隔离区)永远没有 md, 不当欠账(原先每轮 md-batch 白跑一次 claude -p)

        md = md_path_for(pd)

        try:

            if is_rolled(pd):   # 顺延稿: 已并入=挂载日小节里有它的视频链接(force 不重做, 只做合并)

                sec = section_text_of(md) if md.exists() else ""

                if all(f"video/{b}" in sec for b in bvids if b in full_done):

                    continue

            elif not force and md.exists() and MD_NEW_MARKER in section_text_of(md):

                continue  # 已合成(幂等守卫)

        except OSError:

            continue

        days.append(pd)

    return days





def _pending_distill_days(distilled: set) -> list:

    """distill 欠账清单: md 新格式+当日产物齐+账本未记(口径同 maybe_distill 闸门)。"""

    days = []

    for d in sorted((p for p in RESULTS.glob("*") if p.is_dir()), key=lambda p: p.name, reverse=True):

        try:

            pd = dt.datetime.strptime(d.name, "%Y.%m.%d").strftime("%Y-%m-%d")

        except ValueError:

            continue

        if pd in distilled:

            continue

        md = md_path_for(pd)

        try:

            if not md.exists() or MD_NEW_MARKER not in section_text_of(md):

                continue

        except OSError:

            continue

        if not day_full(pd):

            continue

        if is_rolled(pd):

            # 顺延块通常随挂载日一起蒸馏; 只有挂载日已先蒸馏(rolled_pending)或挂载日本身无视频(非 results 日)才单独蒸馏

            t_dir = RESULTS / md_date_for(pd).replace("-", ".")

            if pd not in load_rolled_pending() and t_dir.is_dir():

                continue

        days.append(pd)

    return days





def _run_llm_batch(kind: str, days: list, batch_size: int) -> set:

    """单会话分 chunk 顺序跑一批 LLM 任务。kind='md'|'distill'。返回成功日集合。

    哨兵协议: 每天独立一行 MD_OK/DISTILL_OK <date>(失败 MD_FAIL/DISTILL_FAIL), 收尾 BATCH_DONE。"""

    ok_days = set()

    ok_tok, fail_tok = ("MD_OK", "MD_FAIL") if kind == "md" else ("DISTILL_OK", "DISTILL_FAIL")

    for i in range(0, len(days), batch_size):

        chunk = days[i:i + batch_size]

        if kind == "md":

            # 10/14 素材包(TODO §3-A 15): 写 md 前先零 token 生成 <bvid>.pack.md(抬头/逐字稿分段/画面要点/代码表/分层快照),

            # 会话直接读 pack 下笔, 不再自己翻 567KB vision.json、查代码、算快照; 生成失败=照旧读原件

            for pd in chunk:

                try:

                    subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "services" / "document" / "bilibili" / "build_pack.py"), "--up", UP, "--date", pd],

                                   cwd=ROOT, capture_output=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

                except Exception as e:  # noqa: BLE001

                    log(f"素材包生成失败 {pd}(照旧读原件): {e}")

            pack_rule = ("素材包优先: 原料目录里若有 <bvid>.pack.md(机械生成的抬头行/逐字稿分段/画面要点/代码表/T1~T3 分层技术快照), "

                         "直接用它写小节, 快照数字照抄不重算, 不必再翻 vision.json 原件; 只有 pack 里标 [?]/缺 的项才去查原件或补推断; ")

        else:

            pack_rule = ""

        if kind == "md":

            # 10/12: 非交易日稿顺延到下一交易日 md, 只做合并(追加视频块+挂载注), 不覆盖挂载日自己的内容

            items = "\n".join(

                (f"{n}. {pd}(非交易日稿, 顺延挂 {md_date_for(pd)}): 原料 {RESULTS / pd.replace('-', '.')}/ 的 txt+vision.json, "

                 f"按 sum.md 周末/节假日发布规则**并入** {md_path_for(pd)} 的 {SECTION} 小节(加挂载注, 置于该日视频之前), "

                 f"不得删改该小节已有的其他视频块")

                if is_rolled(pd) else

                (f"{n}. {pd}: 原料 {RESULTS / pd.replace('-', '.')}/ 的 txt+vision.json, "

                 f"整小节覆盖 {md_path_for(pd)} 的 {SECTION} 小节(骨架不存在则按模板在 ### bilibili 下新建)")

                for n, pd in enumerate(chunk, 1))

            prompt = (f"批量合成会话: 依次对下列 {len(chunk)} 天各执行一次 skills/{SKILL_DIR} 的 sum 工作流"

                      f"(先读 skills/{SKILL_DIR}/SKILL.md 路由到 workflows/sum.md, 口径以其最新版为准, "

                      f"锚点=最新一期已合成的 {SECTION} 小节格式)。每一天都是历史回填日期, 走批量改写分支。\n{items}\n"

                      f"规则: {pack_rule}①一天做完再做下一天, 顺序执行不许并行 ②每天覆盖前先读旧小节交叉对比: "

                      f"旧小节里人工补充/纠错且 results 无法复现的信息保留并入新小节并标注来源, 其余以新合成为准; "

                      f"带'挂载注'的顺延视频块(原料不在本日目录)原样保留 "

                      f"③每天完成立即独立一行打印 {ok_tok} <date>; 某天失败打印 {fail_tok} <date> 并继续下一天 "

                      f"④全部结束打印 BATCH_DONE ⑤不 curl markSummarized ⑥{FINAL_RULE}")

        else:

            items = "\n".join(

                (f"{n}. {pd}(非交易日稿): 原料 {md_path_for(pd)} 的 {SECTION} 小节里挂载注标明顺延自 {pd} 的视频块, "

                 f"只蒸馏这一块(信息截止={pd}, 禁用晚于该日的知识与文件)")

                if is_rolled(pd) else

                (f"{n}. {pd}: 原料 {md_path_for(pd)} 的 {SECTION} 小节(信息截止={pd}, 禁用晚于该日的知识与文件)")

                for n, pd in enumerate(chunk, 1))

            prompt = (f"批量沉淀会话: 依次对下列 {len(chunk)} 天各执行一次 skills/{SKILL_DIR} 的 distill 工作流"

                      f"(先读 skills/{SKILL_DIR}/workflows/distill.md)。\n{items}\n"

                      f"规则: ①一天做完再做下一天 ②每天按工作流流程先核销 persona/rules.md 的 [待验证] 规则, "

                      f"再从该日小节提取新规则/案例/语言指纹进 skills/{SKILL_DIR}/persona/(rules.md/cases.md/profile.md/language.md), "

                      f"全带证据锚点; 无货可沉淀也是正常结果 ③每天完成立即独立一行打印 {ok_tok} <date>, 失败打印 {fail_tok} <date> 并继续 "

                      f"④全部结束打印 BATCH_DONE ⑤{FINAL_RULE}")

        timeout = len(chunk) * (MD_TIMEOUT if kind == "md" else DISTILL_TIMEOUT) + BATCH_SLACK

        if kind == "distill":

            if DISTILL_OP_LOCK.exists():

                # 10/14 修: 18:22 电脑重启杀了 18:13 的 distill, 锁残留, 19:00 轮被挡; 持锁进程已死=回收

                try:

                    import psutil

                    _alive = psutil.pid_exists(int(DISTILL_OP_LOCK.read_text(encoding="utf-8").strip() or 0))

                except (ValueError, OSError, ImportError):

                    _alive = True

                if _alive:

                    log("distill 批量跳过: 另一 distill 在进行中(op 锁)")

                    break

                log("distill op 锁残留(持锁进程已死), 回收")

                DISTILL_OP_LOCK.unlink(missing_ok=True)

            DISTILL_OP_LOCK.write_text(str(os.getpid()), encoding="utf-8")

        try:

            log(f"run[{kind}-batch]: {len(chunk)} 天/会话 ({chunk[-1]}..{chunk[0]}), 超时上限 {timeout}s")

            # 10/11 修: prompt 走 stdin(cmd /c 把命令行参数在首个换行截断); 10/12 改走 claude_call(json 信封/成本账本/额度顺延)

            r = claude_call(prompt, tag=f"bili-{kind}-batch:{UP}", permission="skip", timeout=timeout,

                            max_window_waits=WINDOW_WAITS, sentinels=["BATCH_DONE"], extra_args=LEAN_TOOLS)

            # 10/11: 会话输出留档(哨兵缺失时可查原因; 原先全丢, 无从诊断)

            _bl = SCRIPT_DIR / "llm_batch_logs"

            _bl.mkdir(exist_ok=True)

            (_bl / f"{dt.datetime.now():%m%d_%H%M%S}_{UP}_{kind}_{chunk[-1]}_{chunk[0]}.txt").write_text(

                f"exit={r.returncode} subtype={r.subtype} cost=${r.cost_usd} errors={r.errors}\n--- result ---\n{r.result}\n"

                f"--- stderr ---\n{r.stderr_tail}", encoding="utf-8")

            got = {ln.split()[-1] for ln in r.result.splitlines() if ln.strip().startswith(ok_tok)}

            for pd in chunk:

                if pd in got:

                    ok_days.add(pd)

                    log(f"{kind}-batch 完成 {pd}")

                    # 顺延稿并入时挂载日已蒸馏过 → 记待单独蒸馏, 防漏

                    if kind == "md" and is_rolled(pd) and md_date_for(pd) in load_distilled():

                        save_distilled(load_distilled(), load_rolled_pending() | {pd})

                else:

                    log(f"{kind}-batch 未成 {pd}: 哨兵缺失(exit={r.returncode}), 留账下轮续")

            if not r.sentinels.get("BATCH_DONE"):

                log(f"{kind}-batch 警告: BATCH_DONE 缺失(会话中途断/超时? exit={r.returncode} {r.errors}), "

                    f"已成的 {len(got & set(chunk))} 天仍有效")

        finally:

            if kind == "distill":

                DISTILL_OP_LOCK.unlink(missing_ok=True)

        wait_pause("llm-batch")  # chunk 粒度随叫随停

    return ok_days





def llm_batch(full_done: set, batch_size: int, md_force: bool = False, max_days: int = 0):

    """LLM 段总入口: 先批量 md(清欠账), 再批量 distill(账本落账)。下载段产 results 与本段完全分离。

    max_days>0: md 只取"distill 账本未记"的最新 N 天(10/11 用户令桃哥 146 天未 distill 欠账分批, 先做 46;

    已 distill 但 md 旧格式的天不占名额也不在本批改写); distill 只吃 md 就绪的天, 不另截"""

    md_days = _pending_md_days(full_done, force=md_force)

    if max_days > 0:

        distilled = load_distilled()

        md_days = [d for d in md_days if d not in distilled][:max_days]

        log(f"--max {max_days}: md 只取未 distill 的最新 {len(md_days)} 天"

            f"({md_days[-1] if md_days else '-'}..{md_days[0] if md_days else '-'})")

    log(f"llm-batch 段启动: md 欠账 {len(md_days)} 天, chunk={batch_size} 天/会话")

    if md_days:

        _run_llm_batch("md", md_days, batch_size)

    distilled = load_distilled()

    dd = _pending_distill_days(distilled)

    log(f"distill 欠账 {len(dd)} 天(md 就绪+产物齐+账本未记)")

    if dd:

        done = _run_llm_batch("distill", dd, batch_size)

        distilled |= done

        save_distilled(distilled)

    log(f"llm-batch 段结束: distill 账本累计 {len(load_distilled())} 天")





def process_one(v, asr_only):

    """返回 (ok, info, source)。source: 复用/新下/复用+新下(state 记账用)"""

    bvid, pub = v["bvid"], v["pubdate"]

    d = date_dir(pub)

    dl_dir = DOWNLOADS / d

    out_dir = RESULTS / d

    dl_dir.mkdir(parents=True, exist_ok=True)

    out_dir.mkdir(parents=True, exist_ok=True)



    # 先查老原料(2026-09-27 用户拍板): reuse/ 残留的 m4a/mp4 直接硬链, 存在就跳过重新下载

    reused = reuse_raw(bvid, dl_dir)

    if reused:

        log(f"复用老原料 {bvid}: {sorted(reused)}")



    # 下载: 幂等(产物在则跳过), mp4 即使 asr-only 也下——反正以后要跑 vision, 一次下齐省一轮风控暴露

    # 但复用已齐(m4a+mp4 都在)时完全不调 node, 零 B站请求

    mp4, m4a = dl_dir / f"{bvid}.mp4", dl_dir / f"{bvid}.m4a"

    need_m4a = not (m4a.exists() and m4a.stat().st_size > 0)

    need_mp4 = not (mp4.exists() and mp4.stat().st_size > 0)

    downloaded = False

    if need_m4a or need_mp4:

        fetch_cmd = ["node", str(FETCH_JS), "--bvid", bvid, "--out", str(dl_dir), "--mid", MID]

        if UPS[UP].get("name"):

            fetch_cmd += ["--name", UPS[UP]["name"]]  # 新 UP: fetch 侧关键词=UP 名(10/5 多UP化约定)

        ok, info = run_cmd(fetch_cmd, 1800, "download")

        if not ok:

            return False, f"download fail: {info}", "新下"

        downloaded = True

    if not m4a.exists():

        return False, "m4a missing after download", "新下"

    if not asr_only and not mp4.exists():

        return False, "mp4 missing after download", "新下"



    # pubdate 校验(2026-10-01 用户定"你现在就可以做", 防 9/21 视频2 型错位复发):

    # date↔bvid 映射 grep 自 md 视频链接, 老 md 脏链接会把别的日期的视频映射进来;

    # 下载产物 json 的 pubdate 日期必须与索引目标日期一致, 不一致=告警+隔离产物+不归档。

    vj = dl_dir / f"{bvid}.json"

    if vj.exists():

        try:

            actual_pub = json.loads(vj.read_text(encoding="utf-8")).get("pubdate")

        except (OSError, ValueError):

            actual_pub = None

        if actual_pub and date_dir(int(actual_pub)) != d:

            iso = DOWNLOADS / date_dir(int(actual_pub))

            iso.mkdir(parents=True, exist_ok=True)

            for ext in (".json", ".m4a", ".mp4"):

                f = dl_dir / f"{bvid}{ext}"

                if f.exists():

                    f.replace(iso / f.name)  # 隔离到真实日期目录(9/21 人工处置同款路径)

            return False, (f"pubdate 错位: 索引={d} 实际={date_dir(int(actual_pub))}, "

                           f"产物已隔离 {iso.name}/ (疑脏映射, 人工核对后再回填)"), "新下"

    else:

        log(f"警告: {bvid}.json 缺(纯复用老原料), pubdate 校验跳过")



    source = ("复用+新下" if downloaded else "复用") if reused else "新下"



    stages = "asr,correct" if asr_only else "all"

    cmd = [str(VENV_PY), str(PROCESS_PY), "--bvid", bvid,

           "--mp4", str(mp4), "--m4a", str(m4a),

           "--out", str(out_dir), "--stage", stages]

    if LOCAL_CORRECT and not asr_only:

        # 10/7 接入: L4 本地 14B 纠错(召回+终审)。管道内天然错峰: ASR(CPU)→词典→14B(用完即卸)

        # →VLM(15.4G), 同视频串行无显存叠加; ollama 不在=process_video 自身 fail-closed 跳过

        cmd.append("--local-correct")

    ok, info = run_cmd(cmd, PROC_TIMEOUT, "process")

    if not ok:

        return False, f"process fail: {info}", source

    return True, "ok", source





def main():

    ap = argparse.ArgumentParser(description="桃哥 B站视频历史回填")

    ap.add_argument("--dry-run", action="store_true", help="只打印待办和估时, 不执行")

    ap.add_argument("--max", type=int, default=0, help="本次最多处理 N 条(0=不限)")

    ap.add_argument("--asr-only", action="store_true", help="只下载+asr,correct(不占 GPU 的快速通道)")

    ap.add_argument("--bvid", help="只处理指定 bvid(调试)")

    ap.add_argument("--local-correct", action="store_true",

                    help="视频管道追加 L4 本地 14B 谐音纠错(ollama 召回+终审; 缺省关, 10/7 接入)")

    ap.add_argument("--up", default="taoge", choices=sorted(UPS),

                    help="UP 选择(10/7 多UP化): taoge/qushitiange/lubenyuan, 见 ups.json; 缺省桃哥")

    ap.add_argument("--ignore-window", action="store_true", help="跳过时间窗守卫(调试用, 挂机勿用)")

    ap.add_argument("--md-sweep", action="store_true",

                    help="只为已完成产物补写 md(不处理视频): 钩子只在本次 OK 时触发, "

                         "钩子诞生前完成的+崩溃后被补齐的天数会漏写, 用本开关扫一轮(9/27 设计盲区补救)")

    ap.add_argument("--md-force", action="store_true",

                    help="md-sweep 用: 无视'已是新格式'幂等守卫强制重合成"

                         "(skill 口径更新后的全量重跑, 2026-09-29 用户立法)")

    ap.add_argument("--md-months", default="",

                    help="md-sweep 用: 只处理这些月份, 逗号分隔如 2026-09,2026-08"

                         "(索引本身倒序, 叠加后=先 9 月后 8 月, 2026-09-29 用户定)")

    ap.add_argument("--md-max-minutes", type=int, default=0,

                    help="md-sweep 用: 批跑时间预算, 到点停手并打印已完成/剩余清单"

                         "(0=不限; 2h 批跑节奏 2026-09-29 用户定)")

    ap.add_argument("--ignore-pause", action="store_true",

                    help="md-sweep 用: PAUSE 全局暂停期间的特许批跑"

                         "(仅限用户显式排期的任务, PAUSE 文件本身不动, 2026-09-29 起)")

    ap.add_argument("--distill-sweep", action="store_true",

                    help="只为已就绪天数补沉淀 taoge-skill(不处理视频/不写 md): "

                         "md 新格式+当日产物齐+账本未记 才触发(9/28 串行链第三环)")

    ap.add_argument("--from-date", default="", help="只处理发布日>=该日(YYYY-MM-DD, 含)的视频, 配 --to-date 圈区间")

    ap.add_argument("--to-date", default="", help="只处理发布日<=该日(YYYY-MM-DD, 含)的视频")

    ap.add_argument("--desc", action="store_true",

                    help="待办按发布日纯倒序(覆盖优先级分组; 10/2 用户定: 区间回填=倒序推进)")

    ap.add_argument("--stage", choices=["all", "download"], default="all",

                    help="download=只下载+ASR+VLM 产 results, 不触发 md/distill 钩子"

                         "(2026-10-04 用户定: 下载段与 sum+distill 段分开, 好做判断; 缺省 all 兼容旧行为)")

    ap.add_argument("--llm-batch", action="store_true",

                    help="LLM 段批量模式: md 欠账+distill 欠账分 chunk(每会话 --batch-size 天)单会话顺序跑, "

                         "不再每天开一个 claude -p(10/4 用户定: 省固定开销 token)")

    ap.add_argument("--batch-size", type=int, default=BATCH_SIZE, help="llm-batch 每会话天数(默认 5)")

    args = ap.parse_args()

    # 10/7 修: 宿主会话的 ANTHROPIC_MODEL(如 k3)会被子进程 claude -p 继承, 换 key 后模型不存在

    # → 400 秒退(实测 E-replay 8 秒全败)。子 claude 用其自身保存的默认模型, 剥掉该变量。

    os.environ.pop("ANTHROPIC_MODEL", None)

    if args.up != "taoge":

        apply_up(args.up)  # 重挂路径/小节锚/幂等标记/skill 目录(10/7 多UP化)

    if args.local_correct:

        global LOCAL_CORRECT

        LOCAL_CORRECT = True  # 视频管道追加 14B 谐音纠错 L4(10/7 接入)

    lock_mode = ("llm-batch" if args.llm_batch else

                 "distill-sweep" if args.distill_sweep else ("md-sweep" if args.md_sweep else "main"))

    if UP != "taoge":

        lock_mode = f"{UP}-{lock_mode}"   # 跨 UP 可并行(GPU 由 wait_gpu 串行化), 同 UP 同模式仍互斥

    ensure_single_instance(lock_mode)  # 9/28 立法: 同模式单实例; distill-sweep 与 main 允许并发(架构内旁路)



    holidays = load_holidays()

    videos = load_index()

    asr_done, full_done = scan_done()

    done_set = asr_done if args.asr_only else full_done

    priority_dates = load_priority_dates()



    if args.bvid:

        videos = [v for v in videos if v["bvid"] == args.bvid]

        if not videos:

            sys.exit(f"{args.bvid} 不在 2025-01-07 后的索引里")



    state = load_state()

    todo, sunk = [], []

    for v in videos:

        b = v["bvid"]

        if b in done_set:

            continue

        retries = state["bvids"].get(b, {}).get("retries", 0)

        if retries >= MAX_RETRY:

            sunk.append(v)

        else:

            todo.append(v)



    # 日期区间过滤(10/2 用户定: 倒序区间回填 2026-07-08→2026-05-06); 区间即优先级, 不再分组

    if args.from_date or args.to_date:

        lo = dt.date.fromisoformat(args.from_date) if args.from_date else dt.date.min

        hi = dt.date.fromisoformat(args.to_date) if args.to_date else dt.date.max

        if lo > hi:

            # 10/2 事故: 重启把区间写成 --from-date 07-08 --to-date 05-06(口头"07-08→05-06"

            # 是推进方向不是过滤区间), lo>hi 过滤后 todo=0, daemon 一轮"成功=0 失败=0"空转退出,

            # 34 个待重试视频被静默跳过。失败模式脚本内闭环: 倒挂=启动参数错, 显式报死

            sys.exit(f"日期区间倒挂: from={lo} > to={hi}, 过滤结果必为空, 请检查启动参数")

        todo = [v for v in todo if lo <= dt.datetime.fromtimestamp(v["pubdate"]).date() <= hi]



    # 优先级排序(2026-09-27 用户拍板): md 已写 #### 股市 - 桃哥复盘 小节的日期对应的视频排最前,

    # 其余保持时间正序; 稳定排序, 优先级组内仍按 pubdate 升序

    n_pri = sum(1 for v in todo if dt.datetime.fromtimestamp(v["pubdate"]).date() in priority_dates)

    todo.sort(key=lambda v: 0 if dt.datetime.fromtimestamp(v["pubdate"]).date() in priority_dates else 1)

    if args.desc:

        todo.sort(key=lambda v: v["pubdate"], reverse=True)



    mode = "asr-only" if args.asr_only else "全阶段"

    log(f"模式={mode} | 索引(2025-01-07后)={len(videos)} 已完成={len([v for v in videos if v['bvid'] in done_set])} "

        f"待办={len(todo)} (其中 stocks 优先 {n_pri}) 沉底(失败>={MAX_RETRY}次)={len(sunk)}")

    est = len(todo) * (EST_MIN_ASR if args.asr_only else EST_MIN_FULL)

    log(f"估计时长 ≈ {est}min ≈ {est/60:.1f}h")



    if sunk:

        log("沉底清单(不再自动重试, 人工核查):")

        for v in sunk:

            log(f"  {v['bvid']} | {date_dir(v['pubdate'])} | {str(v.get('title'))[:40]} | "

                f"{state['bvids'][v['bvid']].get('last_error', '')}")



    if args.dry_run:

        for v in todo[:50]:

            pri = dt.datetime.fromtimestamp(v["pubdate"]).date() in priority_dates

            log(f"  待办{'[优先]' if pri else '      '} {v['bvid']} | {date_dir(v['pubdate'])} | "

                f"{v.get('duration')}s | {str(v.get('title'))[:40]}")

        if len(todo) > 50:

            log(f"  ... 其余 {len(todo)-50} 条略")

        return



    if args.llm_batch:

        wait_pause(lock_mode)

        llm_batch(full_done, max(1, args.batch_size), md_force=args.md_force, max_days=args.max)

        # 10/7 晚哨兵: 蒸馏厚度校验(rules<6 条=WARN)——防"账本误跳全白天"型静默失职(卢本圆 0 天案, 不再依赖人工发现)

        _rules = ROOT / "skills" / SKILL_DIR / "persona" / "rules.md"

        if _rules.is_file():

            _n = sum(1 for _l in _rules.read_text(encoding="utf-8").splitlines()

                     if _l.startswith("- **") or _l.startswith("- "))

            if _n < 6:

                log(f"⚠WARN persona 厚度异常: {UP} rules 仅 {_n} 条(阈值6)——distill 疑被账本误跳或型态不匹配, 需复查")

        return



    if args.md_sweep:

        # 只补写/重写已完成天数的 md, 不碰视频处理(results 齐备=scan_done 判真, 天然不重做视频→results)

        # 范围枚举以 results 目录为唯一事实, 不走 index.json——cron/DB 管线进来的新视频不在回填索引里

        # (2026-09-29 教训: 9/28、9/29 的视频 index.json 漏收, 按索引枚举会漏天); yyyy.MM.dd 字典序=时间序

        months = {m.strip() for m in args.md_months.split(",") if m.strip()} or None

        budget = args.md_max_minutes * 60 if args.md_max_minutes > 0 else 0

        scope = []

        for d in sorted((p for p in RESULTS.glob("*") if p.is_dir()),

                        key=lambda p: p.name, reverse=True):

            try:

                pd = dt.datetime.strptime(d.name, "%Y.%m.%d").strftime("%Y-%m-%d")

            except ValueError:

                continue

            if months and pd[:7] not in months:

                continue

            bvids = [f.name[:-4] for f in d.glob("BV*.txt")

                     if not f.name.endswith(".raw.txt") and f.stat().st_size > 0]

            if not any(b in full_done for b in bvids):

                continue  # 当天没有任何一条产物齐(txt+vision), 不合成

            scope.append(({"pubdate": dt.datetime.strptime(d.name, "%Y.%m.%d").timestamp()}, pd))

        log(f"md 清扫范围: {len(scope)} 天 (月份过滤={args.md_months or '无'}, "

            f"force={args.md_force}, 时间预算={args.md_max_minutes or '不限'}min, "

            f"ignore_pause={args.ignore_pause})")

        t0 = time.time()

        done = []

        for v, pd in scope:

            if budget and time.time() - t0 > budget:

                log(f"md 清扫时间预算 {args.md_max_minutes}min 用尽, 停手")

                break

            if not args.ignore_pause:

                wait_pause(lock_mode)

            maybe_write_md(v, False, sweep=True, force=args.md_force)

            done.append(pd)

        remaining = [pd for _, pd in scope[len(done):]]

        log(f"md 补写清扫结束: 范围 {len(scope)} 天, 本轮处理 {len(done)} 天, 剩余 {len(remaining)} 天")

        if done:

            log(f"已完成清单: {', '.join(done)}")

        if remaining:

            log(f"剩余清单(等用户再启动): {', '.join(remaining)}")

        return



    if args.distill_sweep:

        distilled = load_distilled()

        before = len(distilled)

        dates = sorted({dt.datetime.fromtimestamp(v["pubdate"]).strftime("%Y-%m-%d") for v in videos}, reverse=True)

        for d in dates:

            wait_pause(lock_mode)

            maybe_distill(d, distilled)

        log(f"distill 清扫结束: 检查 {len(dates)} 天, 本轮新沉淀 {len(distilled)-before}, 账本累计 {len(distilled)}")

        return



    limit = args.max if args.max > 0 else len(todo)

    distilled = load_distilled()  # 串行链第三环账本(钩子用; 清扫走上面的独立分支)

    n_done = n_fail = 0

    for i, v in enumerate(todo[:limit]):

        bvid = v["bvid"]

        log(f"===== [{i+1}/{min(limit, len(todo))}] {bvid} | {date_dir(v['pubdate'])} | {str(v.get('title'))[:40]}")

        wait_pause(lock_mode)  # 随叫随停(9/28 用户定): 视频粒度暂停, 在跑的子进程跑完当前条即停

        if not args.ignore_window:

            wait_window(holidays)

        if not args.asr_only:

            wait_gpu()  # asr-only 是 CPU 任务(见文件头说明), 不查 GPU 才能与 cron vision 并行

        ok, info, source = process_one(v, args.asr_only)

        mark(state, bvid, "done" if ok else "fail", None if ok else info, source)

        if ok:

            n_done += 1

            log(f"OK {bvid}")

            if args.stage != "download":

                maybe_write_md(v, args.asr_only)

                # 串行链第三环: md 就绪且当日产物齐则沉淀(9/28 用户拍板; 不齐则留给 --distill-sweep 兜底)

                maybe_distill(dt.datetime.fromtimestamp(v["pubdate"]).strftime("%Y-%m-%d"), distilled)

            # --stage download: 纯产 results, md/distill 归 --llm-batch 独立段(10/4 用户定两段分离)

        else:

            n_fail += 1

            log(f"FAIL {bvid}: {info} (第{state['bvids'][bvid]['retries']}次)")

        # 每条之间 5-15s 随机(防 B站风控; 健壮性铁律的请求抖动在任务粒度也保一份)

        if i < min(limit, len(todo)) - 1:

            time.sleep(5 + random.random() * 10)



    log(f"本轮结束: 成功={n_done} 失败={n_fail} (累计账本见 {STATE_FILE})")





if __name__ == "__main__":

    main()

