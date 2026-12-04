#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_md_daily.py — 每日盘后 check md 编排器(2026-10-13 用户令: 做成定时任务, Java sys_job 调本脚本)

七步(顺序=用户 CLAUDE.md 口径): ①cls 四小节核对 ①b 龙虎榜(lhb, 零 token) ②三 UP sum ③三 UP distill ④tzzb sum(硬数据+推测层) ⑤tzzb distill ⑥发哥收盘后当日核销
  + 00:00 收尾轮末尾: 龙虎榜历史回填(lhb_backfill, 倒序到 2025-01-07 补完即空转; 06:40 后不开新日, 07:00 前必停, 给 07:50 的 0915 链让路)
  ⑤ 补蒸馏(10/14): 蒸馏完成时把"有数据的账本名单"记进 state; 后续轮次若有数据名单多出来(晚到账本), 只对新增的跑 distill_daily --ledgers
设计=状态驱动增量扫(10/13 用户定: 一个定时任务, 18:00~23:00 每整点 + 00:00 收尾): 每轮先补"上一个交易日"遗留, 再做"今天"——
自选卡例外(11/13 用户令): 只在"下一交易日前一晚"跑——周五不跑(下周一的前夜是周日), 周日晚/节假日前夜只跑 zixuan;
  数据日=上一交易日, target=下一交易日, 截图按运行日找(run_date)再回退数据日; 交易日的遗留日不再跑 zixuan。
每步只做"前置已就绪且还没做"的, 已做的跳过; 晚到的(天哥 18 点后发的稿、23:10 前陆续出齐的 tzzb 账本)由后面的整点轮接上。
tzzb distill 在 00:00 那轮做(账本 23:10 最后一次抓取之后, 当天已出齐); 00:00 没做成的由次日轮作为遗留补。
单实例: 上一轮没跑完(如 18:00 轮跑到 19:30), 19:00 轮直接跳过, 20:00 轮再接。
LLM 步一律串行, 同一时刻只有一个 claude -p(用户立法); 本脚本单实例(上一轮没跑完, 新一轮直接退出)。

用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/document/md/check_md_daily.py [--date yyyy-MM-dd] [--deadline HH:MM] [--only cls,lhb,up,tzzb_sum,tzzb_distill,fage,lhb_backfill] [--dry]
  --only postclose: 10/17 A14① 盘后合成——cls 核对/tzzb 推测层/发哥核销三步的 LLM 活合成 1 个 claude 会话(全量轮默认就是合成; --only cls 等单点一步=照旧单独会话)
  --only index_pit: A7 指数成分/行业时点表动态更新(调样电报/日历/周六对账命中才刷新, 增量写库; 不看交易日)
  --only slot_weekly: A9 时段周检(零 token, 只在周六/周日跑, 不看交易日; 产物 scripts/paperline/vendor/reports/slot_weekly_<yyyyMMdd>.md)
  --date 缺省: 09:00 前(含 00:00 收尾轮)=上一个交易日, 之后=今天; 非交易日直接退出
  --deadline: 过了这个时刻不再开新的 claude 会话(早上兜底轮 07:45, 给 07:50 的 0915 链让路); 缺省=早上轮 07:45, 晚上不限
出口: 0=本轮正常结束(含"有步骤没就绪") 1=有步骤执行失败 2=用法/环境错 3=主步骤正常但收尾步骤有失败(10/17 M14); 末行 JSON:{...} 供 Java 记日志
产物: scripts/services/document/md/logs/check_md_<date>.log(逐轮追加) + scripts/services/document/md/logs/check_md_state.json(cls/tzzb_distill 完成记录)
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[4]
PY = str(ROOT / "scripts" / ".venv" / "Scripts" / "python.exe")


def _flag(name, default=""):
    """chain_flags.txt 同名行(环境变量优先)"""
    import os
    v = os.environ.get(name)
    if v is not None:
        return v
    try:
        for l in (ROOT / "scripts" / "utils" / "llm" / "chain_flags.txt").read_text(encoding="utf-8").splitlines():
            k, _, val = l.split("#")[0].partition("=")
            if k.strip() == name:
                return val.strip()
    except OSError:
        pass
    return default


def OLD_PAPER_ON():
    """10/25 用户令: 旧 paper v1 / v2(导师链报告 / 拟人度 / 权重 / 混合账本 / 决策结算 / 真人对照 / 统计基线 / 做T 复盘 …)不再跑, 脚本归档到 C:/Users/admin/dev/_archive/;
    chain_flags.txt OLD_PAPER=1 才跑(默认 0; 归档后打开会报"文件不存在")"""
    return _flag("OLD_PAPER", "0") == "1"


def T_BOOKS_ON():
    """10/25 用户令: 中行 / 纳指的机械T、决策T、波段T、拿着不T的对照全部停 —— chain_flags.txt T_BOOKS=1 才跑(默认 0)"""
    import os
    v = os.environ.get("T_BOOKS")
    if v is None:
        for l in (ROOT / "scripts" / "utils" / "llm" / "chain_flags.txt").read_text(encoding="utf-8").splitlines():
            k, _, val = l.split("#")[0].partition("=")
            if k.strip() == "T_BOOKS":
                v = val.strip()
    return v == "1"
LOG_DIR = ROOT / "scripts" / "services" / "document" / "md" / "logs"          # logs/ 已在 .gitignore
STATE_F = LOG_DIR / "check_md_state.json"
LOCK_F = LOG_DIR / "check_md.lock"
UP_WINDOW_DAYS = 3        # UP 步只追最近 3 天的欠账(晚到稿/顺延稿); 更早的历史欠账归 backfill
TZZB_DISTILL_AFTER = "23:30"   # tzzb 账本 15:10~23:10 每小时抓, 当天 23:30 前不蒸馏当天(没出齐); 00:00 收尾轮(按上一交易日算)来做(单会话 11 人, 做完不再重做)
TZZB_LEDGERS = next((p for p in (ROOT / "scripts" / "services" / "mentor" / "tzzb" / "tzzb_ledgers.json",
                                 ROOT / "scripts" / "tzzb" / "tzzb_ledgers.json") if p.exists()), None)
CATCHUP_SINCE = "2026-10-13"   # 补"上一个交易日"的起点: 更早的日子由人工/子代理做过, 无状态记录, 不回头重做
LHB_READY_HHMM = "18:00"       # 交易所 16:30~17:30 出齐(公开口径), 东财晚几分钟; 18:00 前抓的 list.json 视为临时版, 下一轮重抓覆盖
LHB_BACKFILL_FROM = "2025-01-07"
LHB_BACKFILL_MAX_DAYS = 150    # 10/14 实测(全量 425 天): 每天 3~5 次请求/平均 16s(含 10s 日间隔), 0 限流; 150 天≈40 分钟/≈500 次; 历史已补完, 现每晚空转 ≈2s
LHB_BACKFILL_UNTIL = "06:40"   # 06:40 后不开新的一天(单日 ≤20s), 07:00 前必停

sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "hermes"))   # 11/11: wx_send 在 utils/hermes, 补路径避免 step_zixuan 推送 ModuleNotFoundError
import mentors as _MENTORS  # noqa: E402  10/17 导师登记表(唯一真源; scripts/utils/lib 已在 sys.path)
sys.path.insert(0, str(ROOT / "scripts" / "services" / "mentor" / "tzzb"))
import check_md_mentors as CM  # noqa: E402  10/31 用户人工白名单，仅控制 tzzb sum+distill
UPS = [(m, "#### " + _MENTORS.get(m)["name"]) for m in _MENTORS.ids("UP")]   # 10/17: 原写死三 UP, 改读登记表(顺序同)
sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"))
LOG_FH = None


def log(msg):
    line = f"[{dt.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    if LOG_FH:
        LOG_FH.write(line + "\n")
        LOG_FH.flush()


# ---------- 交易日 / 目标日 ----------
def _bb():
    """backfill_bilibili 模块(复用其节假日判断与 UP 欠账计算; import 时会解析 argv, 先清空)"""
    saved = sys.argv
    sys.argv = [saved[0]]
    try:
        import backfill_bilibili as b
    finally:
        sys.argv = saved
    return b


def _mkt_off(d, hol):
    """10/17 健壮性 M13: A 股交易所口径的休市日(周末一律休市; 调休上班的周六也不开市)。
    b.is_off_day 是"工作日"口径(holiday-cn isOffDay=false 的调休周六算上班), 只给 B站时间窗用, 不能判交易日"""
    return d.weekday() >= 5 or bool(hol.get(d.isoformat(), False))


def target_date(arg, b):
    hol = b.load_holidays()
    if arg:
        d = dt.date.fromisoformat(arg)
        return d, _mkt_off(d, hol)
    now = dt.datetime.now()
    d = now.date()
    if now.hour < 9:                      # 次日早上的兜底轮: 补的是上一个交易日
        d -= dt.timedelta(days=1)
        while _mkt_off(d, hol):
            d -= dt.timedelta(days=1)
        return d, False
    return d, _mkt_off(d, hol)


def prev_trading_day(d, b):
    hol = b.load_holidays()
    x = d - dt.timedelta(days=1)
    while _mkt_off(x, hol):
        x -= dt.timedelta(days=1)
    return x


def next_trading_day(d, b):
    hol = b.load_holidays()
    x = d + dt.timedelta(days=1)
    while _mkt_off(x, hol):
        x += dt.timedelta(days=1)
    return x


def is_eve_of_next_trade(data_day, run_day, b):
    """data_day 的下一个交易日的前一晚 == run_day（2026-11-13 用户令：自选卡只在这晚跑）"""
    return next_trading_day(data_day, b) == run_day + dt.timedelta(days=1)


def md_path(d):
    return ROOT / "md" / f"{d.year}S{(d.month - 1) // 3 + 1}" / f"{d.isoformat()}.md"


def section(text, head):
    """取 md 小节正文(从标题行到下一个同级或更高级标题前); 不存在=None"""
    level = len(head) - len(head.lstrip("#"))
    m = re.search(rf"^{re.escape(head)}\s*$", text, re.M)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def filled(sec, min_chars=40):
    return sec is not None and len(re.sub(r"\s+", "", re.sub(r"<!--[\s\S]*?-->", "", sec))) >= min_chars


# ---------- 状态 ----------
def load_state():
    try:
        return json.loads(STATE_F.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def mark_done(state, d, step, info="", **extra):
    state.setdefault(d.isoformat(), {})[step] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "info": info, **extra}
    save_state(state)


def save_state(state):
    STATE_F.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- 子进程 / claude ----------
def run(cmd, label, timeout_s=3600):
    log(f"  $ {label}")
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        log(f"  ✗ {label} 超时 {timeout_s}s")
        return 1, ""
    out = (r.stdout or "") + (r.stderr or "")
    tail = [l for l in out.splitlines() if l.strip()][-3:]
    log(f"  {'✓' if r.returncode == 0 else '✗'} exit={r.returncode} | " + " / ".join(t[:150] for t in tail))
    return r.returncode, out


def claude(prompt, tag, sentinel, timeout=3600):
    from claude_call import call, LEAN_ARGS
    t0 = time.time()
    # 10/15 A13①: 精简参数(去动态系统提示/斜杠命令/MCP + 工具白名单; 提示词按文件路径读 skill, 不依赖斜杠命令)
    r = call(prompt, tag=tag, permission="skip", timeout=timeout, sentinels=[sentinel], extra_args=LEAN_ARGS + ["--tools", "Read,Write,Edit,Grep,Glob,Bash"])
    hit = bool(r.sentinels.get(sentinel))
    log(f"  claude[{tag}] {'✓' if hit else '✗'} {time.time() - t0:.0f}s ${r.cost_usd:.2f}"
        + ("" if hit else f" | {' | '.join(r.errors)[:200]} | 末行: {(r.result or '').strip().splitlines()[-1][:80] if (r.result or '').strip() else '空'}"))
    return hit, r.result or ""


class Ctx:
    def __init__(self, d, deadline, dry, batch=False, run_date=None):
        self.d, self.deadline, self.dry = d, deadline, dry
        self.run_date = run_date or d   # 11/13: 自选卡按“运行日”找截图（周日跑、数据日=周五）
        self.md = md_path(d)
        self.results = {}       # step -> 完成/跳过/失败 + 原因
        self.tzzb_has_data = None   # tzzb_sum 本轮算出的"有数据账本"名单(⑤补蒸馏用); None=本轮没算
        self.batch = batch      # 10/17 A14①: True=cls/tzzb 推测层/fage 的 LLM 活先登记, 由 postclose 步合成 1 个会话
        self.jobs = []

    def can_llm(self):
        return not self.deadline or dt.datetime.now().strftime("%H:%M") < self.deadline

    def md_text(self):
        return self.md.read_text(encoding="utf-8") if self.md.exists() else ""


# ---------- 10/17 A14①「盘后合成」: cls 核对 / tzzb 推测层 / 发哥核销 三步都是读当天 md 写各自小节 → 同一轮里合成 1 个 claude 会话 ----------
POSTCLOSE_STEPS = ("cls", "tzzb_sum", "fage")
POSTCLOSE_LABEL = {"cls": "cls 四小节核对", "tzzb_sum": "tzzb 推测层", "fage": "发哥当日核销"}


def llm_task(c, step, tag, sentinel, body, tail, timeout, on_ok, fail_msg="失败"):
    """batch 模式=登记待合成(返回占位结果, 由 step_postclose 回填); 否则=立即单独跑(与改造前逐字相同的提示词)"""
    if c.batch:
        c.jobs.append({"step": step, "tag": tag, "sentinel": sentinel, "body": body, "tail": tail, "timeout": timeout, "on_ok": on_ok, "fail": fail_msg})
        return "待盘后合成"
    ok, out = claude(body + tail, tag, sentinel, timeout=timeout)
    return on_ok(out) if ok else fail_msg


def step_postclose(c):
    if c.dry:
        names = [s for s in POSTCLOSE_STEPS if str(c.results.get(s, "")).startswith("dry: 将")]
        return f"dry: 将把 {'+'.join(names)} 合成 1 个会话" if len(names) >= 2 else ("dry: 单步照旧" if names else "dry: 无 LLM 任务")
    jobs, c.jobs = c.jobs, []
    if not jobs:
        return "无待合成任务"
    if not c.can_llm():
        for j in jobs:
            c.results[j["step"]] = "跳过(已过截止时刻)"
        return f"跳过(已过截止, {len(jobs)} 项未做)"
    if len(jobs) == 1:      # 只有一项: 按原单步提示词/标签跑, 行为与改造前一致
        j = jobs[0]
        ok, out = claude(j["body"] + j["tail"], j["tag"], j["sentinel"], timeout=j["timeout"])
        c.results[j["step"]] = j["on_ok"](out) if ok else j["fail"]
        return f"单项 {j['step']}: {c.results[j['step']]}"
    parts = [f"### 任务{i}: {POSTCLOSE_LABEL[j['step']]}(完成标记 {j['sentinel']})\n{j['body']}" for i, j in enumerate(jobs, 1)]
    prompt = (f"本会话是 check md「盘后合成」({c.d.isoformat()}): 依次完成下面 {len(jobs)} 个互相独立的任务。它们都是读当天 md 写各自的小节, "
              "互不改对方的小节; 一个任务做完再做下一个(按编号顺序)。某个任务做不成就跳过它、继续后面的任务, 做不成的任务不写它的完成标记。"
              "读文件只读需要的段, Bash 输出过长先截断。\n\n" + "\n\n".join(parts) + "\n\n"
              "最终回复(会话最后一条消息)的格式: 每个任务先用 1~5 行说明做了什么(cls 核对写修了什么, 没问题写'无需修正'; tzzb 推测层逐行复述 SPEC_OK 行); "
              "然后把已完成任务的完成标记各占一行单独写出(这一行只写标记本身); 最后一行只写: POSTCLOSE_DONE")
    from claude_call import call, LEAN_ARGS
    t0 = time.time()
    sents = [j["sentinel"] for j in jobs]
    r = call(prompt, tag="checkmd-postclose", permission="skip", timeout=sum(j["timeout"] for j in jobs), sentinels=sents + ["POSTCLOSE_DONE"],
             extra_args=LEAN_ARGS + ["--tools", "Read,Write,Edit,Grep,Glob,Bash"])
    out = r.result or ""
    res = []
    for j in jobs:
        hit = bool(r.sentinels.get(j["sentinel"]))
        c.results[j["step"]] = j["on_ok"](out) if hit else j["fail"]
        res.append(f"{j['step']} {'✓' if hit else '✗'}")
    log(f"  claude[checkmd-postclose] {' / '.join(res)} {time.time() - t0:.0f}s ${r.cost_usd:.2f}"
        + ("" if all(r.sentinels.get(s) for s in sents) else f" | {' | '.join(r.errors)[:200]}"))
    return f"合成 {len(jobs)} 项: {' / '.join(res)}" + (" (有项目失败)" if not all(r.sentinels.get(s) for s in sents) else "")


# ---------- ① cls 四小节核对 ----------
def step_cls(c, state):
    if state.get(c.d.isoformat(), {}).get("cls"):
        return "已完成"
    t = c.md_text()
    need = {h: filled(section(t, h)) for h in ("## 午评", "## 午间涨停分析", "## 收评", "## 涨停分析")}
    if not (need["## 收评"] and need["## 涨停分析"]):
        return f"未就绪(收评/涨停分析还没灌进 md: {[h for h, ok in need.items() if not ok]})"
    if not c.can_llm():
        return "跳过(已过截止时刻)"
    if c.dry:
        return "dry: 将跑 cls 核对"
    prompt = (f"执行 check-cls-md 流程(先读 skills/check-cls-md/SKILL.md, 按其检查流程做), 对 {c.d.isoformat()} 检查并修正 "
              f"{c.md.relative_to(ROOT).as_posix()} 里 cls OCR 填充的四小节(午评/午间涨停分析/收评/涨停分析): 列错位、丢字断词、错字、缺张都要修; "
              "缺图或解析失败按 SKILL 的补齐办法处理。任务优先, 禁反问, 不要改其他小节。")
    tail = "最终回复(会话最后一条消息)先用 3~8 行列出修了什么(没问题就写'无需修正'), 最后一行只写: CLS_CHECK_DONE"

    def ok(out):
        mark_done(state, c.d, "cls", ("盘后合成会话" if c.batch else (out.strip().splitlines()[0][:200] if out.strip() else "")))
        return "完成"
    return llm_task(c, "cls", "checkmd-cls", "CLS_CHECK_DONE", prompt, tail, 2400, ok)


# ---------- ①b 龙虎榜(零 token): 东财当日榜出了就抓 + 整节覆盖 md ### 龙虎榜 ----------
def _json_tail(out):
    for l in reversed(out.splitlines()):
        if l.startswith("JSON:"):
            try:
                return json.loads(l[5:])
            except ValueError:
                return {}
    return {}


def lhb_done(c):
    """完成判据: md ### 龙虎榜 → #### 概况 里已有总表(至少一行 "名 代码" 数据行), 且原始数据不是 18:00 前抓的临时版"""
    sec = section(c.md_text(), "### 龙虎榜")
    if not sec:
        return False
    m = re.search(r"^#### 概况\s*$([\s\S]*?)(?=^#### |\Z)", sec, re.M)
    # 表头随模板可改(fetch_lhb 从模板现读), 判据不认表头文字, 只认"至少一行首格是 '名 6位代码' 的数据行"
    if not (m and re.search(r"^\| [^|\n]+ \d{6} \|", m.group(1), re.M)):
        return False
    try:
        L = json.loads((ROOT / "downloads" / "lhb" / c.d.strftime("%Y.%m.%d") / "list.json").read_text(encoding="utf-8"))
        return L.get("fetched_at", "") >= f"{c.d.isoformat()} {LHB_READY_HHMM}"
    except (OSError, ValueError):
        return True     # 表在、原始数据被挪走: 以 md 为准, 不重抓


def step_lhb(c, state):
    if lhb_done(c):
        return "已完成"
    if c.dry:
        return "dry: 将跑 fetch_lhb --write(前置=东财当日龙虎榜已出, 空榜=未就绪)"
    rc, out = run(["node", "scripts/services/lhb/internal/fetch_lhb.mjs", "--date", c.d.isoformat(), "--write"], "龙虎榜 fetch_lhb --write", 900)
    j = _json_tail(out)
    try:   # 10/16 用户令: 实测东财每天几点出齐——每次抓都记 时刻/只数/条数(16:00~18:00 每 20 分钟一轮的盘后抓取任务写这里), 攒一周定正式时刻
        with open(ROOT / "downloads" / "lhb" / "ready_log.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"day": c.d.isoformat(), "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "rc": rc,
                                 "stocks": j.get("stocks"), "records": j.get("records")}, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
    if rc == 3:
        return "未就绪(东财当日龙虎榜还没出, 下一轮再试)"
    if rc == 0 and j.get("md") == "无复盘节(只存json)":
        return "跳过(md 无 ## 复盘 节, 只存 json)"
    if rc == 0 and lhb_done(c):
        # 记首次就绪时刻(整点轮粒度), 积累几天即得"东财每天几点出齐"的实测
        mark_done(state, c.d, "lhb", f"{j.get('stocks')} 只/{j.get('records')} 条, 请求 {j.get('requests')} 次, {j.get('secs')}s")
        return f"完成({j.get('stocks')} 只, 请求 {j.get('requests')} 次)"
    if rc == 0 and j.get("provisional"):
        return "未就绪(18:00 前抓到的是临时版, 下一轮重抓)"
    return f"失败(exit {rc}{', 反爬' if rc == 5 else ''}: {str(j.get('msg', ''))[:120]})"


def step_ztpool(c, state):
    """10/14 用户定: 财联社涨停池 → md ## 涨停梯队(fetch_cls_pool.mjs --write; 只覆盖空小节或本脚本写过的, 人工内容不动)。
    注意: 财联社池子只给"最近一个交易日", 只能当天(或次日开盘前)抓, 补不了历史"""
    sec = section(c.md_text(), "## 涨停梯队") or ""
    if f"> 财联社涨停池 {c.d.isoformat()}" in sec:
        return "已完成"
    if sec.strip():
        return "跳过(小节已有人工内容)"
    import datetime as _dt
    if c.d != _dt.date.today() and not (c.d == _dt.date.today() - _dt.timedelta(days=1) and _dt.datetime.now().hour < 9):
        return "跳过(财联社池只给最近一个交易日, 补不了历史)"
    if c.dry:
        return "dry: 将跑 fetch_cls_pool --write"
    rc, out = run(["node", "scripts/services/document/cls/fetch_cls_pool.mjs", "--write"], "涨停梯队 fetch_cls_pool --write", 300)
    j = _json_tail(out)
    if rc == 0 and j.get("tradeDate") != c.d.isoformat():
        return f"未就绪(池子交易日={j.get('tradeDate')}, 不是 {c.d})"
    if rc == 0 and str(j.get("md") or "").startswith("已写"):   # 10/16 修: ST 小节同时写时 md="已写+ST股已写", 原 == 判成失败
        mark_done(state, c.d, "ztpool", f"涨停 {j.get('zt')} / 炸板 {j.get('zb')} / 跌停 {j.get('dt')}")
        return f"完成(涨停 {j.get('zt')} 只)"
    return f"失败(exit {rc}: {j.get('md') or str(out[-1:])[:120]})"


def step_cb_auction(c, state):
    """10/22 用户令: 转债集合竞价过程特征每天自动攒(scripts/services/market/internal/cb_auction_features.py, 零网络零 token, 读当天新浪竞价快照)"""
    D = c.d.isoformat()
    raw = ROOT / "downloads" / "market" / D / "call_auction_open_raw.jsonl"
    out = ROOT / "downloads" / "market" / D / "cb_auction_features.jsonl"
    if out.exists() and out.stat().st_mtime > raw.stat().st_mtime if raw.exists() else out.exists():
        return "已完成"
    if not raw.exists():
        return "跳过(当天没有竞价快照)"
    if c.dry:
        return "dry: 将跑 cb_auction_features"
    rc, o = run([str(PY), "-X", "utf8", "scripts/services/market/internal/cb_auction_features.py", "--date", D], "转债竞价特征", 300)
    return f"完成({sum(1 for _ in out.open(encoding='utf-8'))} 只转债)" if rc == 0 and out.exists() else f"失败(exit {rc})"


# ---------- ②③ 三 UP sum + distill(复用 backfill_bilibili --llm-batch, 自带幂等与 distill 锁) ----------
def step_up(c, b):
    lo = (c.d - dt.timedelta(days=UP_WINDOW_DAYS)).isoformat()
    hi = c.d.isoformat()
    parts = []
    for up, _head in UPS:
        b.apply_up(up)
        _asr, full = b.scan_done()
        md_p = [x for x in b._pending_md_days(full) if lo <= x <= hi]
        dist = b.load_distilled()
        dd_p = [x for x in b._pending_distill_days(dist) if lo <= x <= hi]
        if not md_p and not dd_p:
            parts.append(f"{up}=无欠账")
            continue
        if not c.can_llm():
            parts.append(f"{up}=跳过(过截止)")
            continue
        if c.dry:
            parts.append(f"{up}=dry(md {md_p} / distill {dd_p})")
            continue
        n = max(1, len([x for x in md_p if x not in dist]))
        rc, out = run([PY, "-X", "utf8", "scripts/services/document/bilibili_backfill/backfill_bilibili.py", "--up", up, "--llm-batch", "--max", str(n)],
                      f"{up} llm-batch --max {n}(md {md_p} / distill {dd_p})", timeout_s=2 * 3600)
        b.apply_up(up)
        dist2 = b.load_distilled()
        left = [x for x in b._pending_distill_days(dist2) if lo <= x <= hi]
        parts.append(f"{up}={'完成' if rc == 0 and not left else f'未完(exit {rc}, 余 {left})'}")
    return "; ".join(parts)


# ---------- ④ tzzb sum: 硬数据层(零 token, 每轮覆盖) + 推测层(LLM, 有硬数据且无【推测】的才补) ----------
def step_tzzb_sum(c):
    ledgers = _load_ledgers()
    ledgers = CM.filter_enabled(ledgers)   # 10/31 用户白名单；暂停者保留为样例/负样本，不更新sum+distill
    if not c.md.exists():
        return "未就绪(当日 md 不存在)"
    # 10/17 A13: 先按导师登记表补齐 + 排序同花顺小节(模板里不再需要写死导师名; 无数据写占位), 再按小节生成
    if not c.dry:
        run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/order_tzzb_sections.py", "--date", c.d.isoformat(), "--write"], "同花顺小节补齐/排序(前)", 120)
    # 只做 md 骨架里已有小节的高手(tzzb_ledgers.json 含观察中的新账本, 还没建 skill/md 小节的不写)
    heads = {re.sub(r"\s+", "", m.group(1)) for m in re.finditer(r"^#### (.+)$", c.md_text(), re.M)}
    ledgers = [L for L in ledgers if re.sub(r"\s+", "", L["name"]) in heads]
    if c.dry:
        return f"dry: 将跑 gen_tzzb_md ×{len(ledgers)} + 推测层"
    run(["node", "scripts/services/market/quotes/fetch_quotes.mjs", "--market", "cb", "--trends-all"], "cb 分时归档(土豆 sum 前置)", 900)
    has_data, gen_fail = [], []
    for L in ledgers:
        rc, out = run(["node", "scripts/services/mentor/tzzb/gen_tzzb_md.mjs", "--ledger", L["ledger"], "--date", c.d.isoformat(), "--write"],
                      f"gen_tzzb_md {L['ledger']}", 300)
        if rc == 0 and "覆盖" in out:
            has_data.append(L)
        elif rc != 0:
            gen_fail.append(L["ledger"])   # 10/17 健壮性 M15: 生成失败原先被当"无数据"吞掉
    _ex = set()   # 10/24 用户: 样例导师照常(有当天账本才做, 停更的自然不做); 原 10/18 "退出 paper 的导师不蒸馏、不补【推测】" 取消
    c.tzzb_has_data = sorted((L.get("skill") or L["ledger"]) for L in has_data if L.get("kind") == "pos" and L["ledger"] not in _ex)
    run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/order_tzzb_sections.py", "--date", c.d.isoformat(), "--write"], "同花顺小节补齐/排序(后: 刷新占位)", 120)
    t = c.md_text()
    todo = []
    for L in has_data:
        sec = None
        for m in re.finditer(r"^#### (.+)$", t, re.M):
            if re.sub(r"\s+", "", m.group(1)) == re.sub(r"\s+", "", L["name"]):
                sec = section(t, m.group(0))
                break
        if sec is not None and "【推测】" not in sec and L["ledger"] not in _ex:
            todo.append(L)
    head = f"有数据 {len(has_data)}/{len(ledgers)}" + (f"; gen_tzzb_md 失败 {gen_fail}" if gen_fail else "")
    if not todo:
        return f"{head}, 推测层已齐"
    if not c.can_llm():
        return f"{head}, 推测层待补 {[L['ledger'] for L in todo]}(过截止)"
    names = ", ".join(f"{L['ledger']}(#### {L['name']})" for L in todo)
    prompt = (f"按 skills/tzzb-skill/workflows/sum.md 的【推测】层规则, 为 {c.d.isoformat()} 补写以下高手在 "
              f"{c.md.relative_to(ROOT).as_posix()} 对应小节末尾的【推测】段: {names}。"
              "硬数据层已由 gen_tzzb_md 写好, 只读不改; 推测必须带锚点, 原文/数据没有的不硬凑。逐人串行, 每完成一人打印一行 SPEC_OK <ledger>。")
    tail = "最终回复(会话最后一条消息)开头逐行复述全部 SPEC_OK 行, 最后一行只写: TZZB_SPEC_DONE"
    r = llm_task(c, "tzzb_sum", "checkmd-tzzb-spec", "TZZB_SPEC_DONE", prompt, tail, 3000,
                 lambda out: f"{head}, 推测层补 {len(todo)} 人完成", f"{head}, 推测层补 {len(todo)} 人失败")
    return f"{head}, 推测层补 {len(todo)} 人待盘后合成" if r == "待盘后合成" else r


# ---------- ⑦ 07 复盘(10/16 晚用户定; 10/17 定稿: 答案到了就跑 + 到点兜底) ----------
# 链日 D 的 07 优先拿 D 的标准答案复盘; 等到兜底时刻答案仍没到(如 tzzb 选手当天空仓不报单/没上传、UP 没发视频)就不再等, 按"无答案"跑:
#   tzzb 导师(含土豆转债) = 账本 lastNavDate ≥ D(D 的成交日内/隔夜上传都行, 次日 15:10 起的抓取会补上)
#   桃哥 / 天哥 = D 当天视频总结进 D 的 md 小节
#   卢本圆 = 他次日早盘前发的视频讲 D 的操作, 挂在下一交易日 md 的本人小节 → 下一交易日 md 小节有内容即 D 的答案到了
#   对照组 = 设计上没有真人答案, D 收盘后的市场事实齐了就跑(无需等)
#   兜底时刻: UP 22:00 / tzzb 23:40(同花顺最后一轮 23:10 抓取跑完之后; 23:40 专门的 --only review07 轮, 兜底链通常 3~6 条, 23:59 前跑完); 卢本圆的答案本来就在次日, 兜底=次日 22:00
#   保险: 等满 REVIEW_GIVEUP_TD 个交易日仍没跑成(停机/漏轮)也按无答案跑
# 每轮扫 今天 + 往前几个交易日里还没 07 的链日(补停机漏掉的); 当天没跑链(无 live-<日> 目录, 如停更的冲5000w)=不跑
# 发起=交给 review07_queue.py 排队执行器(无窗口, 同时最多 4 条, 输出进 run_dir/review07.log); 每链日只跑一次(已有 07_review.md=跳过), 排队后 4 小时仍无产物重发, 最多 2 次
REVIEW_UP_HEAD = dict(UPS)
REVIEW_NEXT_DAY = {"lubenyuan"}     # 答案在下一交易日 md
REVIEW_NO_LABEL = {"control"}       # 永远没有答案
REVIEW_GIVEUP_TD = 2                # 保险: 漏轮/停机时最多等 N 个交易日
REVIEW_FALLBACK_UP, REVIEW_FALLBACK_TZZB = "22:00", "23:40"   # 兜底时刻(答案日当天); 10/17 审计高-1: tzzb 22:10 那轮抓取可能 22:34 才完 → 兜底挪到 23:10 那轮抓取之后的 23:40(专门定时)
REVIEW_SINCE = "2026-10-15"         # 全链 07 从 10/15 起才有; 更早的链日不回头补


def _review_chains():
    """10/17: 原解析 accounts.mjs 文本, 改读导师登记表(UP + tzzb + 对照, 顺序同 accounts 槽位)"""
    return _MENTORS.ids()


def _next_td(d, hol):
    x = d + dt.timedelta(days=1)
    while _mkt_off(x, hol):
        x += dt.timedelta(days=1)
    return x


def _td_between(a, b_, hol):
    """a 之后到 b_(含)的交易日数"""
    n, x = 0, a
    while x < b_:
        x += dt.timedelta(days=1)
        n += 0 if _mkt_off(x, hol) else 1
    return n


def _review_label(sk, day, today, hol):
    """(答案到了?, 说明)"""
    d8 = day.strftime("%Y%m%d")
    if sk in REVIEW_NO_LABEL:
        return (dt.datetime.now() >= dt.datetime.combine(day, dt.time(15, 30)) or day < today), "对照组无真人答案, 收盘后即跑"
    if sk in REVIEW_UP_HEAD:
        md_day = _next_td(day, hol) if sk in REVIEW_NEXT_DAY else day
        f = md_path(md_day)
        txt = f.read_text(encoding="utf-8") if f.exists() else ""
        return filled(section(txt, REVIEW_UP_HEAD[sk]) or ""), ("次日视频已进下一交易日 md" if sk in REVIEW_NEXT_DAY else "当日视频已进 md")
    try:
        nav = json.loads((ROOT / "downloads" / "tzzb" / sk / "state.json").read_text(encoding="utf-8")).get("lastNavDate", "")
    except (OSError, ValueError):
        nav = ""
    return str(nav) >= d8, "真人账本已到"


def _wait_last_fetch(today, hol):
    """10/17 审计 Q-1: 23:40 兜底时 23:10 那轮同花顺抓取可能还没抓到某些导师(18 位约 30 分钟) → 兜底前先等这轮把"还没答案"的导师抓完。
    只等: 今天有链、还没 07、账本还没到今天、且这轮(23:10 起)还没抓到的 tzzb 导师; 最多等到 23:52(留 07 跑完的时间), 5 分钟没进展就不等。
    这轮根本没在跑(没有任何导师 23:10 后被抓过、也没有抓取锁)=不等。返回说明"""
    if _mkt_off(today, hol):
        return ""
    d8 = today.strftime("%Y%m%d")
    rnd = dt.datetime.combine(today, dt.time(23, 10))
    stop = dt.datetime.combine(today, dt.time(23, 52))
    lock = ROOT / "downloads" / "tzzb" / "_guard" / "fetch.lock"

    def fetched_at(sk):
        try:
            s = json.loads((ROOT / "downloads" / "tzzb" / sk / "state.json").read_text(encoding="utf-8"))
            t = dt.datetime.fromisoformat(s["lastFetch"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
            return t, str(s.get("lastNavDate") or "")
        except Exception:   # noqa: BLE001
            return None, ""
    tz = [sk for sk in _MENTORS.ids("tzzb") if (ROOT / "results" / f"{sk}_chain" / f"live-{d8}").exists()
          and not (ROOT / "results" / f"{sk}_chain" / f"live-{d8}" / "slots" / "review" / "07_review.md").exists()]
    waited, last_n = 0, None
    while True:
        st = {sk: fetched_at(sk) for sk in tz}
        need = [sk for sk, (t, nav) in st.items() if nav < d8 and (t is None or t < rnd)]
        running = lock.exists() or any(t and t >= rnd for t, _ in st.values())
        if not need or not running or dt.datetime.now() >= stop:
            break
        if last_n is not None and len(need) == last_n and waited >= 300 and not lock.exists():
            break
        if len(need) != last_n:
            last_n, waited = len(need), 0
        time.sleep(30)
        waited += 30
    return (f"等最后一轮抓取: 仍未抓到 {need}" if need and running else "") if tz else ""


def step_review07(c, state):
    now, today = dt.datetime.now(), dt.date.today()
    hol = _bb().load_holidays()
    if not c.dry and dt.time(23, 40) <= now.time() < dt.time(23, 59) and c.d == today:
        w = _wait_last_fetch(today, hol)
        if w:
            log(f"  [review07] {w}(到点仍兜底)")
        now = dt.datetime.now()
    days, x = [c.d], c.d
    if c.d >= today - dt.timedelta(days=1):   # 今天/昨天那轮顺带扫更早还没核销的链日
        for _ in range(REVIEW_GIVEUP_TD + 2):
            x -= dt.timedelta(days=1)
            while _mkt_off(x, hol):
                x -= dt.timedelta(days=1)
            if x.isoformat() >= max(CATCHUP_SINCE, REVIEW_SINCE):
                days.append(x)
    started, done, waiting, skipped, jobs = [], 0, [], [], []
    for day in days:
        d8 = day.strftime("%Y%m%d")
        rec = state.setdefault(day.isoformat(), {}).setdefault("review07", {})
        # 整日重跑过的日子(scripts/temp/rerun_<日>/, 如 10/16): 账本已换成重跑结果, 07 复盘重跑的 asof 目录; 合入(MERGED)前不跑
        rerun = ROOT / "scripts" / "temp" / f"rerun_{d8}"
        if rerun.exists() and not (rerun / "MERGED").exists():
            waiting.append(f"{day:%m-%d} 全部(等重跑合入)")
            continue
        for sk in _review_chains():
            rd = ROOT / "results" / f"{sk}_chain" / (f"asof-{d8}" if rerun.exists() else f"live-{d8}")
            if not rd.exists() or (rd / "ABORTED").exists():   # 10/21: 用户令停掉的链日(半截产物)不做 07, 省 token
                continue
            if (rd / "slots" / "review" / "07_review.md").exists() or (rd / "07_review.md").exists():
                done += 1
                r = rec.setdefault(sk, {})
                if not r.get("ingested") and not c.dry and (r.get("at") or sk != "taoge"):   # 本步发起的 07 → 经 Java 接口入链路表(应用未重启/接口失败=下轮再试)
                    try:
                        import urllib.parse, urllib.request
                        q = urllib.parse.urlencode({"skill": sk, "mode": "ASOF" if rerun.exists() else "LIVE", "date": d8, "slot": "review"})
                        with urllib.request.urlopen(urllib.request.Request(f"http://localhost:8888/api/paper/chain/ingest?{q}", method="POST"), timeout=60) as resp:
                            if json.loads(resp.read().decode("utf-8")).get("code") == "200":
                                r["ingested"] = dt.datetime.now().isoformat(timespec="seconds")
                                save_state(state)
                    except Exception as e:   # noqa: BLE001
                        log(f"  07 入库 {sk} {day} 未成功(下轮重试): {str(e)[:120]}")
                continue
            ready, why = _review_label(sk, day, today, hol)
            if not ready:
                ans_day = _next_td(day, hol) if sk in REVIEW_NEXT_DAY else day      # 答案应该出现的那天
                cut = REVIEW_FALLBACK_TZZB if sk not in REVIEW_UP_HEAD else REVIEW_FALLBACK_UP
                if dt.datetime.now() >= dt.datetime.combine(ans_day, dt.time(int(cut[:2]), int(cut[3:]))) or _td_between(day, today, hol) >= REVIEW_GIVEUP_TD:
                    ready, why = True, f"兜底(到 {ans_day:%m-%d} {cut} 答案仍没到)"
            if not ready:
                waiting.append(f"{sk}@{day:%m-%d}")
                continue
            r = rec.get(sk) or {}
            if r.get("at") and (now - dt.datetime.fromisoformat(r["at"])).total_seconds() < 4 * 3600:
                waiting.append(f"{sk}@{day:%m-%d}(排队/跑着)")
                continue
            if r.get("n", 0) >= 2:
                skipped.append(f"{sk}@{day:%m-%d}(已发 2 次仍无产物)")
                continue
            if c.dry or not c.can_llm():
                waiting.append(f"{sk}@{day:%m-%d}({'dry 将跑: ' + why if c.dry else '过截止'})")
                continue
            jobs.append({"skill": sk, "date": d8, "asof": str(rerun / "sb") if rerun.exists() else ""})
            rec[sk] = {"at": now.isoformat(timespec="seconds"), "n": r.get("n", 0) + 1, "why": why}
            started.append(f"{sk}@{day:%m-%d}({why})")
    if jobs:   # 交给排队执行器: 同时最多 REVIEW07_MAX(默认 4)条, 跑完一条补一条(scripts/services/document/md/review07_queue.py; 耗时记 logs/review07_runs.jsonl)
        if not c.dry and OLD_PAPER_ON():   # OLD_PAPER 10/21 用户批迁移: 原 15:50 决策结算定时任务删除 → 每轮 07 发起前先跑一次机械结算(幂等), 07 素材包读它的结果
            run([PY, "-X", "utf8", "scripts/paperline/vendor/settle_decisions.py", "--date", c.d.isoformat()], "决策结算(机械, 原 15:50 任务迁到 07 前)", 600)
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "md"))
        import review07_queue
        review07_queue.enqueue(jobs)
        save_state(state)
    return (f"新排队 {len(started)}: {', '.join(started) or '-'} | 已有 {done} | 等答案 {', '.join(waiting) or '-'}"
            + (f" | 不跑 {', '.join(skipped)}" if skipped else ""))


# ---------- ⑤ tzzb distill(单会话 11 人, 23:30 后才做, 做完记状态+有数据名单; 之后晚到的账本只补蒸馏新增的) ----------
def _load_ledgers():
    if not TZZB_LEDGERS:
        raise RuntimeError("tzzb_ledgers.json 缺失（新旧路径都没有）")
    return json.loads(TZZB_LEDGERS.read_text(encoding="utf-8"))


def tzzb_has_data(c):
    """有数据的正样本账本名单: 本轮 tzzb_sum 算过就用它; 否则只读跑 gen_tzzb_md(不带 --write, 有数据=stdout 非空)"""
    if c.tzzb_has_data is not None:
        return c.tzzb_has_data
    ledgers = _load_ledgers()
    ledgers = CM.filter_enabled(ledgers)   # 10/31 用户白名单；暂停者保留为样例/负样本，不更新sum+distill
    heads = {re.sub(r"\s+", "", m.group(1)) for m in re.finditer(r"^#### (.+)$", c.md_text(), re.M)}
    got = []
    for L in ledgers:
        if L.get("kind") != "pos" or re.sub(r"\s+", "", L["name"]) not in heads:
            continue
        try:
            r = subprocess.run(["node", "scripts/services/mentor/tzzb/gen_tzzb_md.mjs", "--ledger", L["ledger"], "--date", c.d.isoformat()],
                               cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0 and r.stdout.strip():
            got.append(L.get("skill") or L["ledger"])
    c.tzzb_has_data = sorted(got)   # 10/24 用户: 蒸馏本来就只给当天有账本记录的导师做(停更的自然不做), 样例导师照常蒸馏(他们的新交易也是正负样例); 去掉 10/18 "退出 paper 的不蒸馏"
    return c.tzzb_has_data


def step_tzzb_distill(c, state, morning):
    """当天 23:30 前不做当天(账本没出齐); 次日那轮作为"上一个交易日遗留"来做"""
    rec = state.get(c.d.isoformat(), {}).get("tzzb_distill")
    if rec:
        return _tzzb_distill_late(c, state, rec)
    if not morning and c.d == dt.date.today() and dt.datetime.now().strftime("%H:%M") < TZZB_DISTILL_AFTER:
        return "留到 00:00 收尾轮(当天账本 23:10 前才出齐)"
    if not c.can_llm():
        return "跳过(过截止)"
    if c.dry:
        return f"dry: 将跑 distill_daily(白名单内当日有数据者; 完成时记名单 {tzzb_has_data(c)})"
    has = tzzb_has_data(c)     # 先取名单再蒸馏: 蒸馏期间晚到的账本不在名单里, 下一轮会被当新增补上(宁可多补一次不漏)
    # 10/17 晚用户定: 当天没报单(账本没有当天记录 = md 小节无硬数据)的导师不调模型; 报了单但持仓不动 / 空仓无操作的照常蒸馏(分析他为什么拿着)
    if not has:
        mark_done(state, c.d, "tzzb_distill", "当日全部导师无账本记录, 未调模型", ledgers=[])
        return "完成(当日无人报单, 未调模型)"
    # 11/7 P3.5: distill 素材包要读 as-of 情境卡 → 先把当天/近期样本重建，再蒸馏；失败不拦蒸馏
    for _led in has:
        try:
            run([PY, "-X", "utf8", "scripts/services/mentor/internal/samples_build.py", "--ledger", _led],
                f"蒸馏前情境样本 {_led}", 600)
        except Exception as e:   # noqa: BLE001
            log(f"[samples_build] {_led} 失败 {e!r}")
    rc, out = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/distill_daily.py", "--date", c.d.isoformat(), "--ledgers", ",".join(has)], f"tzzb distill_daily({len(has)} 人有当日记录)", 7200)   # 10/30 实测 15 人 3 会话共约 85 分钟, 原 4000s 必超时
    if "ALL_DISTILL_DONE" in out:
        mark_done(state, c.d, "tzzb_distill", next((l for l in out.splitlines() if "哨兵" in l), "")[:200], ledgers=has)
        return f"完成(有数据 {len(has)} 家已记名单)"
    return "失败"


def _tzzb_distill_late(c, state, rec):
    """已蒸馏过: 有数据名单比蒸馏时多出来的(晚到账本)只补这几家; 旧记录(10/14 前, 无名单)以当前名单为基线不补跑"""
    now_has = tzzb_has_data(c)
    base = rec.get("ledgers")
    if base is None:
        if c.dry:
            return f"已完成(旧记录无名单, 将以当前 {len(now_has)} 家为基线)"
        rec["ledgers"] = now_has
        save_state(state)
        return f"已完成(旧记录, 补记基线名单 {len(now_has)} 家)"
    new = [x for x in now_has if x not in base]
    if not new:
        return "已完成"
    if not c.can_llm():
        return f"晚到 {new} 待补蒸馏(过截止)"
    if c.dry:
        return f"dry: 将补蒸馏晚到的 {new}(distill_daily --ledgers)"
    rc, out = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/distill_daily.py", "--date", c.d.isoformat(), "--ledgers", ",".join(new)],
                  f"tzzb 补蒸馏晚到 {new}", 7200)
    if "ALL_DISTILL_DONE" in out:
        rec["ledgers"] = sorted(set(base) | set(new))
        rec.setdefault("late", []).append({"at": dt.datetime.now().isoformat(timespec="seconds"), "ledgers": new})
        save_state(state)
        return f"补蒸馏晚到 {new} 完成"
    return f"补蒸馏晚到 {new} 失败"


# ---------- ⑥ 发哥收盘后当日核销 ----------
def _fage_ledger(c, spec):
    """机械层(零 token, 11/4 用户批): 指数/情绪两类推演 → forecast_ledger, 带同昨基线; 不依赖 LLM 核销行"""
    if not spec.exists():
        return ""
    if c.dry:
        return " · 账本dry"
    rc, _ = run([PY, "-X", "utf8", "scripts/utils/lib/forecast_fage.py", "--date", c.d.isoformat()], "发哥推演入预测账本(机械)", 120)
    return "" if rc == 0 else " · 账本失败"


def step_fage(c):
    spec = ROOT / "downloads" / "wechat" / "fage" / c.d.isoformat() / "spec.md"
    ledger = _fage_ledger(c, spec)
    t = c.md_text()
    sec = section(t, "#### 红旗大街发哥")
    if sec is not None and "【核销 当日】" in sec:
        return "已完成" + ledger
    meta = spec.parent / "meta.json"
    if not spec.exists() and meta.exists() and (spec.parent / "text.md").exists() and not c.dry and c.can_llm():
        # 10/22 凌晨: 10/19 起 hermes 只做了抓取挂载(meta / text), 没写 spec.md(SKILL 说的"hermes 半截") → 这里先补蒸馏再核销, 原来只报"未就绪"
        body = (f"按 skills/fage-skill/SKILL.md 的「入口①」第 2~4 步, 给 {c.d.isoformat()} 发哥文章补盘前蒸馏: 读 {(spec.parent / 'text.md').relative_to(ROOT).as_posix()}, "
                f"按「蒸馏口径」(五维度、每条必须有可证伪锚点、只压缩原文、原文没有就不写)写 {spec.relative_to(ROOT).as_posix()}(纯文本, 每行一条【推演要点】...), "
                f"然后跑 node scripts/services/document/wechat/fetch_wechat.mjs --remount --account fage --date {c.d.isoformat()} --write 重挂载。任务优先, 禁反问, 不改其他文件。")
        ok, _ = claude(body + "最终回复最后一行只写: FAGE_SPEC_DONE", "checkmd-fage-spec", "FAGE_SPEC_DONE", timeout=1200)
        if not ok or not spec.exists():
            return "补蒸馏失败(hermes 只挂了原文没写 spec.md)"
        t = c.md_text()
        ledger = _fage_ledger(c, spec)   # 刚补出来的 spec 也要进账本
    if not spec.exists():
        return "未就绪(当日发哥盘前推演未挂载: 没贴链接或没做盘前蒸馏)" + ledger
    if not filled(section(t, "## 收评")):
        return "未就绪(收评还没进 md)" + ledger
    if not c.can_llm():
        return "跳过(过截止)" + ledger
    if c.dry:
        return "dry: 将跑发哥核销" + ledger
    prompt = (f"按 skills/fage-skill/SKILL.md 的「入口②: 收盘后当日核销」, 对 {c.d.isoformat()} 发哥盘前推演做当日核销: "
              f"推演要点在 {spec.relative_to(ROOT).as_posix()} 与 {c.md.relative_to(ROOT).as_posix()} 的 #### 红旗大街发哥 小节, "
              "当日实际看同一 md 的收评/涨停分析节(需要时可读 scripts/paperline/vendor/facts/ 当日事实包)。核销行写进该小节, 格式按 SKILL(【核销 当日】命中x 半命中x 打脸x 不可证x · ...), "
              "跨日判断只核当日能核的部分并注明后续观察。任务优先, 禁反问, 不改其他小节。")
    return llm_task(c, "fage", "checkmd-fage", "FAGE_VERIFY_DONE", prompt, "最终回复最后一行只写: FAGE_VERIFY_DONE", 1800, lambda out: "完成" + ledger)


# ---------- 自选常态化（11/9 晚用户令） ----------
# 11/9 晚用户强调：自选 = 东方财富 App《自选》→《全部》标签页，**只认《全部》**，不要被「持仓/观/涨价/AI硬件/半导体/固…」等其他分组标签影响。
# watchlist_user.json 里的 11/11自选 分组只存《全部》标签页的完整快照；其他分组（冰雪/机器人/传媒等）是历史概念整理，不参与自选推荐。
ZIXUAN_GROUP = "11/11自选"   # 兼容旧配置；实际用 _zixuan_group(wl) 取最新《MM/DD自选》分组


def _zixuan_group(wl):
    """watchlist_user.json 里最新的《MM/DD自选》分组；没有则回退 ZIXUAN_GROUP。"""
    ks = []
    for k in (wl.get("groups") or {}):
        m = re.fullmatch(r"(\d{2})/(\d{2})自选", str(k))
        if m:
            ks.append((m.group(1), m.group(2), k))
    return max(ks)[2] if ks else ZIXUAN_GROUP


def _zixuan_snaps(d):
    """今天落盘的自选截图：hermes 旧路径 downloads/tmp/zixuan_<YYYYMMDD>/ + 微信图下载
    downloads/wx_images/<D>/wl_*.jpg + CLI 中继落盘 downloads/kline/<D>/zixuan_snaps/*.jpg"""
    out = []
    snap_dir = ROOT / "downloads" / "tmp" / f"zixuan_{d.strftime('%Y%m%d')}"
    if snap_dir.exists():
        out += sorted(snap_dir.glob("*.jpg"))
    for name in (d.strftime("%Y.%m.%d"), d.isoformat()):   # route_image 用点号目录; 兼容历史横线目录
        wx = ROOT / "downloads" / "wx_images" / name
        if wx.exists():
            out += sorted(wx.glob("wl_*.jpg"))
    for name in (d.strftime("%Y.%m.%d"), d.isoformat()):   # kline 批次目录用点号；兼容横线
        zs = ROOT / "downloads" / "kline" / name / "zixuan_snaps"
        if zs.exists():
            out += sorted(zs.glob("*.jpg"))
    return sorted(set(out))


def _zixuan_prev_close(d):
    """上一交易日各票收盘价（优先用当日 kline_day 的 preClose；没有则找最近一个有数据的目录）"""
    base = ROOT / "downloads" / "market"
    out = {}
    for p in sorted(base.iterdir()):
        if not p.is_dir() or p.name[:2] != "20" or p.name >= d.isoformat():
            continue
        f = p / "kline_day.jsonl"
        if not f.exists() or not f.stat().st_size:
            continue
        tmp = {}
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            tmp[o.get("symbol", "")[-6:]] = o.get("close")
        if tmp:   # 有数据才认（周末空目录跳过）
            out = tmp
    return out


def _zixuan_mechanical(d):
    """零 token 机械版：读 watchlist_user.json 最近自选 + 当日日线，按涨幅分档输出。"""
    wl_path = ROOT / "scripts" / "services" / "liveline" / "internal" / "watchlist_user.json"
    try:
        wl = json.loads(wl_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "自选机械版失败：watchlist_user.json 读不到"
    codes = (wl.get("groups") or {}).get(_zixuan_group(wl)) or []
    if not codes:
        return f"自选机械版失败：watchlist_user.json 里没有 {_zixuan_group(wl)} 分组"
    day = {}
    f = ROOT / "downloads" / "market" / d.isoformat() / "kline_day.jsonl"
    if f.exists():
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            day[o.get("symbol", "")[-6:]] = o
    prev = _zixuan_prev_close(d)
    up, flat, down, cb = [], [], [], []
    for code, name in codes:
        o = day.get(code)
        if not o:
            continue
        p = prev.get(code)
        cl = o.get("close") or 0
        if p:
            pct = (cl / p - 1) * 100
        elif o.get("preClose"):
            pct = (cl / o["preClose"] - 1) * 100
        else:
            continue
        row = (pct, f"{name}({code}) {pct:+.2f}%")
        if code[:2] in ("11", "12"):
            cb.append(row)
        elif pct >= 4.5:
            up.append(row)
        elif pct > 0:
            flat.append(row)
        else:
            down.append(row)
    def fmt(rows, head):
        if not rows:
            return []
        return [head] + [f"- {x[1]}" for x in sorted(rows, reverse=True)]
    lines = [f"# {d.isoformat()} 自选（机械版 · 当晚未收到截图）", "", f"来源：watchlist_user.json《{_zixuan_group(wl)}》{len(codes)} 只"]
    try:   # 11/9 晚：昨日大盘日内形态 + 明日状态概率（与 signals / 盯盘共用同一份数据底座）
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import regime_intraday as _RI
        import regime_day as _RD
        prow = _RI.get(d.isoformat())   # 收盘后生成 = 用当天形态（盘中才用 prev）
        if not prow:
            _, prow = _RI.prev(d.isoformat())
        if prow and prow.get("market_tag"):
            lines.append(f"大盘日内形态：{prow.get('market_tag')}" + (f"（分水岭 {prow.get('分水岭')}）" if prow.get("分水岭") else ""))
        lab = (_RD.get(d.isoformat()) or {}).get("分级")
        tp = _RD.transitions().get(lab) if lab else None
        if tp:
            lines.append(f"明日概率（今日{lab}→）：" + " / ".join(f"{k} {v:.0%}" for k, v in tp.items() if k != "n"))
    except Exception:   # noqa: BLE001
        pass
    lines.append("")
    lines += fmt(up, "## 强势（≥+4.5%）")
    lines += fmt(flat, "## 上涨")
    lines += fmt(down, "## 下跌")
    lines += fmt(cb, "## 转债")
    return "\n".join(lines)


def _zixuan_llm(d):
    """DEPRECATED 2026-11-11：最终卡改走 zixuan_pipeline.generate_card_text（单源 plan + LLM 结构化 JSON）；
    本函数保留作历史参考，step_zixuan 已不再调用。
    11/9 晚用户批：自选推荐 LLM 版——读《全部》自选 + 数据底座（K线族/市况/日内形态/转移概率/用户案例），
    调一次 claude -p 生成 T+1 推荐（概念 / 情绪龙头 / 重点关注 三类）。"""
    wl_path = ROOT / "scripts" / "services" / "liveline" / "internal" / "watchlist_user.json"
    try:
        wl = json.loads(wl_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    codes = (wl.get("groups") or {}).get(_zixuan_group(wl)) or []
    if not codes:
        return None
    day = {}
    f = ROOT / "downloads" / "market" / d.isoformat() / "kline_day.jsonl"
    if f.exists():
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            day[o.get("symbol", "")[-6:]] = o
    prev = _zixuan_prev_close(d)
    # K 线族
    fam_rows = {}
    try:
        import sys as _s
        _s.path.insert(0, str(ROOT / "scripts" / "services" / "kline" / "internal"))
        import shape_lib as SL
        for code, _ in codes:
            if code[:2] in ("11", "12"):
                continue
            r = SL.query(code, d.isoformat())
            if r:
                g = r.get("全期") or {}
                fam_rows[code] = f"族{r.get('fam')}(n={r.get('n')}) 票型{r.get('票型')} 次日收{g.get('次日收 P25/中/P75')} 次日最高{g.get('次日最高 P25/中/P75')}"
    except Exception:   # noqa: BLE001
        pass
    # 情境相似（11/9 晚用户批：先情境后形状，跨日跨票）
    sim_rows = {}
    try:
        import sys as _s3
        _s3.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import similar_context as SC2
        for code, _ in codes:
            if code[:2] in ("11", "12"):
                continue
            r = SC2.query(code, d.isoformat(), k=20)
            if r:
                st = r.get("次日统计") or {}
                sim_rows[code] = f"情境{r.get('情境')} 相似日{st.get('n')}个 次日收{st.get('次日收 P25/中/P75')} 最高{st.get('次日最高 P25/中/P75')} 最低{st.get('次日最低 P25/中/P75')}"
    except Exception:   # noqa: BLE001
        pass
    # 用户案例（按票匹配）
    case_rows = []
    try:
        cf = ROOT / "results" / "kline" / "cases.jsonl"
        if cf.exists():
            want = {c for c, _ in codes}
            for line in cf.read_text(encoding="utf-8").splitlines():
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if o.get("code") in want:
                    case_rows.append(f"{o.get('name')}({o.get('code')}) {o.get('截止日')} 事实:{json.dumps(o.get('事实') or {}, ensure_ascii=False)[:300]}")
    except OSError:
        pass
    # 真实决策案例检索：不只找同票截图，还找同情境下选手当时怎么买、后来怎么卖。
    try:
        import sys as _sc
        _sc.path.insert(0, str(ROOT / "scripts" / "ontology" / "core"))
        import case_retrieval as CR
        for t in (focused_themes or [])[:3]:
            stocks0 = (life.get(t) or {}).get("个股") or []
            if stocks0:
                c0 = stocks0[0].get("code")
                if c0:
                    R = CR.retrieve(CR.query_situation(c0, d.isoformat(), side="买"))
                    case_rows.append(CR.render(R)[:1400])
    except Exception as e:   # noqa: BLE001
        case_rows.append(f"案例检索失败: {e!r}")
    # 市况 + 日内形态 + 明日概率 + 最近一次买入腿 T+1 验证（闭环回读）
    ctx_lines = []
    try:
        vfiles = sorted(p for p in (ROOT / "results" / "_live").glob("20*/leg_verify.json") if p.parent.name <= d.isoformat())
        if vfiles:
            vv = json.loads(vfiles[-1].read_text(encoding="utf-8"))
            stv = vv.get("全部") or {}
            if stv:
                ctx_lines.append(f"买入腿T+1验证({vv.get('verified_date')}): n={stv.get('n')} 冲高概率{stv.get('冲高概率')}")
        pfs = sorted(p for p in (ROOT / "results" / "_live").glob("20*/review/plan_review.json") if p.parent.parent.name <= d.isoformat())
        if pfs:
            ctx_lines.append(f"最近计划核销: {pfs[-1].relative_to(ROOT).as_posix()}（含挂单/成交/次日结果；需要细节用 Read）")
    except Exception:   # noqa: BLE001
        pass
    try:
        import sys as _s2
        _s2.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import regime_intraday as RI
        import regime_day as RD
        ri = RI.get(d.isoformat()) or (RI.prev(d.isoformat())[1] or {})
        if ri:
            ctx_lines.append(f"大盘日内形态: {ri.get('market_tag')}" + (f"（分水岭 {ri.get('分水岭')}）" if ri.get("分水岭") else ""))
        rg = RD.get(d.isoformat()) or {}
        if rg:
            ctx_lines.append(f"市况: {rg.get('标签')} 上涨占比 {rg.get('上涨占比')} 涨停 {rg.get('涨停')} 跌停 {rg.get('跌停')}")
            tp = RD.transitions().get(rg.get("分级")) if rg.get("分级") else None
            if tp:
                ctx_lines.append("明日概率: " + " / ".join(f"{k} {v:.0%}" for k, v in tp.items() if k != "n"))
    except Exception:   # noqa: BLE001
        pass
    # ===== 11/9 晚用户令 v3：题材生命周期聚焦（区分真机会 vs 一日游）=====
    life = {}
    focused_themes = []
    try:
        import sys as _s9
        _s9.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "md"))
        import theme_lifecycle as TL
        life = TL.analyze(d.isoformat())
        focused_themes = [t for t, v in TL.focused(d.isoformat(), top=5)]
    except Exception:   # noqa: BLE001
        pass
    # ===== 11/9 晚用户令 v2：题材分组 + 龙头/次龙头/跟风 + 数量基准+动态 =====
    theme_of, theme_n, board_of = {}, {}, {}
    try:
        import sys as _s6
        _s6.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "runtime"))
        import world_snapshot as WS
        u = WS.themes_union(d.isoformat(), "15:00:00") or {}
        for c_, info in (u.get("code") or {}).items():
            theme_of[c_] = info.get("themes") or []
            board_of[c_] = int(info.get("board") or 0)
        theme_n = u.get("theme_n") or {}
    except Exception:   # noqa: BLE001
        pass
    name_of = {}
    for _g, arr in (wl.get("groups") or {}).items():
        for c_, n_ in arr:
            name_of.setdefault(c_, n_)
    try:   # 11/9 晚：题材票的名称从 security_master 补（之前只有代码）
        sm = ROOT / "downloads" / "market" / d.isoformat() / "security_master.jsonl"
        if sm.exists():
            for line in sm.open(encoding="utf-8", errors="replace"):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                c_ = o.get("code")
                if c_ and o.get("name") and c_ not in name_of:
                    name_of[c_] = o["name"]
    except OSError:
        pass
    cand = {}
    for code, name in codes:
        cand[code] = {"name": name, "watch": True}
    for c_ in theme_of:
        if c_ in cand or c_[:2] in ("11", "12") or c_ not in day:
            continue
        cand[c_] = {"name": name_of.get(c_, c_), "watch": False}
    n_theme = len([t for t, n_ in theme_n.items() if n_ >= 2])
    target = 50 + min(30, n_theme * 3)   # 数量 = 基准 50 + 动态（≥2 家题材 × 3，上限 30）
    rows2 = []
    for c_, info in cand.items():
        o = day.get(c_)
        if not o:
            continue
        p_ = prev.get(c_)
        pct_ = ((o.get("close") or 0) / p_ - 1) * 100 if p_ else ((o.get("close") or 0) / (o.get("preClose") or 1) - 1) * 100
        rows2.append({"code": c_, "name": info["name"], "watch": info["watch"], "pct": pct_,
                      "board": board_of.get(c_, 0), "themes": theme_of.get(c_) or []})
    rows2.sort(key=lambda x: (-x["board"], -x["pct"], -int(x["watch"])))   # 11/9 晚修正：组内按板高/涨幅排，★自选只做标记不改顺序
    rows2 = rows2[:max(target, len(codes))]
    # 补 fam/sim（对最终池子）
    fam2, sim2 = {}, {}
    try:
        import sys as _s7
        _s7.path.insert(0, str(ROOT / "scripts" / "services" / "kline" / "internal"))
        import shape_lib as SL2
        for r in rows2:
            if r["code"][:2] in ("11", "12"):
                continue
            try:
                q = SL2.query(r["code"], d.isoformat())
                if q:
                    g_ = q.get("全期") or {}
                    fam2[r["code"]] = f"族{q.get('fam')} 次日收{g_.get('次日收 P25/中/P75')} 高{g_.get('次日最高 P25/中/P75')}"
            except Exception:   # noqa: BLE001
                pass
    except Exception:   # noqa: BLE001
        pass
    try:
        import sys as _s8
        _s8.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import similar_context as SC3
        for r in rows2:
            if r["code"][:2] in ("11", "12"):
                continue
            try:
                q = SC3.query(r["code"], d.isoformat())
                if q:
                    st = q.get("次日统计") or {}
                    sim2[r["code"]] = (f"n={st.get('n')} 高{st.get('次日最高 P25/中/P75')} 低{st.get('次日最低 P25/中/P75')}"
                                      + f" | 冲高≥2%:{st.get('次日冲高≥+2%概率')}% ≥3%:{st.get('次日冲高≥+3%概率')}% 先破-1%:{st.get('次日先跌破-1%概率')}%")
            except Exception:   # noqa: BLE001
                pass
    except Exception:   # noqa: BLE001
        pass
    # 按题材分组（只认 ≥2 家的题材；组内按 板高/涨幅 排）
    by_theme, no_theme = {}, []
    for r in rows2:
        ts = [t for t in r["themes"] if theme_n.get(t, 0) >= 2]
        if not ts:
            no_theme.append(r)
            continue
        t0 = max(ts, key=lambda t: theme_n.get(t, 0))
        by_theme.setdefault(t0, []).append(r)
    # 11/9 晚 v3.1：只给聚焦方向；个股直接用 md 列表（不依赖题材库名字对齐）
    pool_lines = []
    shown = set()
    def _bd(s):
        import re as _re
        if not s or s == "--":
            return 0
        m = _re.search(r"(\d+)板", s)
        return int(m.group(1)) if m else (1 if "首板" in s else 0)
    for t in (focused_themes or []):
        if t in ("其他", "ST 股"):
            continue
        v = life.get(t) or {}
        stocks = v.get("个股") or []
        if not stocks:
            continue
        head = f"### {t}【{v.get('阶段', '?')}】{v.get('涨停家数', 0)}家(变化{v.get('家数变化', 0):+d}) 最高{v.get('最高板', 0)}板 2板+{v.get('2板以上', 0)}"
        pool_lines.append(head)
        if v.get("归因"):
            pool_lines.append(f"归因：{v['归因']}")
        ordered = sorted(stocks, key=lambda s: (-_bd(s.get("board")), str(s.get("seal_t") or "99:99")))[:4]
        for i, s in enumerate(ordered):
            code = s.get("code") or ""
            o = day.get(code)
            pct = 0.0
            if o:
                p0 = prev.get(code)
                pct = ((o.get("close") or 0) / p0 - 1) * 100 if p0 else ((o.get("close") or 0) / (o.get("preClose") or 1) - 1) * 100
            role = "龙头" if i == 0 else ("次龙头" if i == 1 else "跟风")
            mark = "★自选" if code in {c for c, _ in codes} else ""
            line = f"- [{role}] {s.get('name')}({code}) {pct:+.2f}% {s.get('board')} 涨停{s.get('seal_t')} | {s.get('logic')}{mark}"
            if fam2.get(code):
                line += f" | {fam2[code]}"
            if sim2.get(code):
                line += f" | 相似{sim2[code]}"
            pool_lines.append(line)
            shown.add(code)
    # 用户自选里不在聚焦方向的，单独一句提示（不给详情，避免平铺）
    rest_watch = [f"{n}({c})" for c, n in codes if c not in shown]
    if rest_watch:
        pool_lines.append(f"### 自选池其余（不在聚焦方向，明日只看不动）：{'、'.join(rest_watch[:20])}{'…' if len(rest_watch) > 20 else ''}")
    # watch_seed：续板 / 断板观察 / 字辈必须进入模型候选，不得只看当日 md 涨停榜。
    try:
        seed_doc = json.loads((ROOT / "results" / "_live" / d.isoformat() / "watch_seed.json").read_text(encoding="utf-8"))
        for z in seed_doc.get("zibei") or []:
            pool_lines.append(f"字辈:{z.get('py')} 近10日{z.get('n')}只/lift={z.get('lift')}/sync3={z.get('sync3')} 成员:{'、'.join(z.get('members_lu10') or [])}")
        for e in (seed_doc.get("seed") or [])[:30]:
            pool_lines.append(f"- {e.get('name')}({e.get('code')}) [{'/'.join(e.get('tags') or [])}] {'；'.join(e.get('why') or [])}")
    except (OSError, ValueError):
        pool_lines.append("watch_seed: missing（字辈/断板观察不得据此判空）")
    prompt = f"""你是 A 股短线交易助手。今天是 {d.isoformat()}，收盘后为下一交易日生成自选推荐。

## 一、大盘情境
{chr(10).join(ctx_lines) or "缺"}

## 二、候选池（按题材分组；组内 龙头/次龙头/跟风；★=用户自选）
{chr(10).join(pool_lines)}

## 三、历史案例（同票 K 线截图，含板型/封板时间）
{chr(10).join(case_rows[:10]) or "无匹配"}

## 四、输出要求（聚焦，不平铺；T+1 盘中卖，不是收盘卖）
只给上面 3~5 个聚焦方向，每个方向：
1. **阶段判断**（新生/发酵/高潮）+ 一句话逻辑（用 md 归因）。
2. **只给 1~2 只可做的票**（龙头/次龙头），跟风票明确写"不碰"。
3. 每只票给四条，**必须用"冲高概率"不是"收盘均值"**：
   - T 日买点（低吸/回封，价格双写）
   - **T+1 卖点：冲高 +2%~+3% 就卖**（引用"次日冲高≥+2%概率"和"≥+3%概率"）
   - **必须先扛的回撤**（引用"次日先跌破-1%概率"）
   - 失效位
4. 明确写出**不碰的题材**（一日游/退潮）。
最后给**明日聚焦顺序**（1-3 个方向，最多 3 个）。
**禁止**用"次日收盘均值"当预期收益——那是拿不住收盘的假设，会误导。
输出完整报告，从"# 2026-11-10 聚焦"标题开始，不要只给补充/增量。
不编造数据。
最终回复最后一行只写: ZIXUAN_DONE"""
    # 11/10：思维框架统一维护在 liveline/prompts/zixuan.md，避免代码里另写一套。
    prompt_file = ROOT / "scripts" / "services" / "liveline" / "prompts" / "zixuan.md"
    if prompt_file.exists():
        prompt = prompt.split("## 四、输出要求", 1)[0] + "\n\n" + prompt_file.read_text(encoding="utf-8")
    ok, out = claude(prompt, f"checkmd-zixuan-{d.strftime('%Y%m%d')}-{dt.datetime.now().strftime('%H%M%S')}", "ZIXUAN_DONE", timeout=None)   # 每次完整生成，避免续写旧会话把补充说明误当新卡
    return out if ok else None




def step_leg_verify(c, state):
    """11/10 用户令：验证前一交易日买入腿的 T+1 可卖结果；结果落盘，供今晚自选与次日聚焦读取。"""
    verify_day = prev_trading_day(c.d, _bb())
    rc, out = run([PY, "-X", "utf8", "scripts/services/mentor/internal/leg_verify.py", "--date", verify_day.isoformat(), "--json"], f"买入腿T+1验证 {verify_day}", 300)
    if rc != 0:
        return f"失败(exit {rc})"
    try:
        result = json.loads(out[out.find("{"):])
    except (ValueError, IndexError):
        return "失败(无 JSON 输出)"
    result.update({"verified_date": verify_day.isoformat(), "generated_at": dt.datetime.now().isoformat(timespec="seconds")})
    dst = ROOT / "results" / "_live" / c.d.isoformat() / "leg_verify.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return f"完成(验证 {verify_day}，匹配 {result.get('matched', 0)} 腿)"


def _wx_send():
    """11/11: wx_send 在 scripts/utils/hermes；调用时再补路径，避免进程早于代码更新启动时漏 path。"""
    p = str(ROOT / "scripts" / "utils" / "hermes")
    if p not in sys.path:
        sys.path.insert(0, p)
    import wx_send
    return wx_send


def step_stance(c, state):
    """md 更新后抽取股票三态，供次日 signals.load_stance(<D) 使用；零 token。"""
    if c.dry:
        return "dry: 将更新 check_md_stance.json"
    rc, out = run([PY, "-X", "utf8", "scripts/temp/check_md_stance_20261202.py", "--date", c.d.isoformat()],
                  "check-md 三态 stance", 120)
    return "完成" if rc == 0 else f"失败({(out or '')[-120:]})"


def step_pool_signal(c, state):
    """12/2 用户令: 所有沉淀后的固定收尾——采集池/盯盘池/信号 三项日审（零 token）。"""
    if c.dry:
        return "dry: 将写 pool_signal_review.md"
    rc, out = run([PY, "-X", "utf8", "scripts/services/liveline/internal/daily_pool_signal_review.py", "--date", c.d.isoformat()],
                  "池子/信号日审", 300)
    return "完成" if rc == 0 else f"失败({(out or '')[-120:]})"


def step_zixuan(c, state):
    """11/9 晚用户令：20:00 轮无条件推微信要《自选》标签页截图；收到→生成推荐；23:00 还没收到→机械版。
    11/13 用户令：自选卡只在“下个交易日前一晚”跑——周五不跑（下周一是下一交易日，前夜是周日），
    周日晚/节假日前夜跑，数据日=上一个交易日，target=下一个交易日。
    状态：results/_live/<D>/zixuan_state.json"""
    b = _bb()
    if not is_eve_of_next_trade(c.d, c.run_date, b):
        eve = next_trading_day(c.d, b) - dt.timedelta(days=1)
        return f"跳过：{c.run_date} 不是下个交易日前夜（{c.d} 的下一交易日 {next_trading_day(c.d, b)} 前夜={eve}；自选卡改到期前一晚）"
    hm = dt.datetime.now().strftime("%H:%M")
    sf = ROOT / "results" / "_live" / c.d.isoformat() / "zixuan_state.json"
    try:
        st = json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if st.get("done"):
        return f"跳过(已完成:{st.get('mode')})"
    snaps = _zixuan_snaps(c.run_date) or _zixuan_snaps(c.d)
    st["snap_count"] = len(snaps)
    mechanical_txt, plan = None, None
    try:
        import zixuan_pipeline as ZP
        ZP.build(c.d.isoformat())   # 同时写 zixuan_plan.json，供次日聚焦复用
        plan = json.loads((ROOT / "results" / "_live" / c.d.isoformat() / "zixuan_plan.json").read_text(encoding="utf-8"))
        mechanical_txt, _m, plan = ZP.generate_card_text(c.d.isoformat(), use_llm=False, plan=plan)
    except Exception as e:   # noqa: BLE001
        log(f"  zixuan 管道失败 {e!r}")

    def _push_text(txt):
        return ("【置信 55% · 样本：题材与个股分层统计 · 失效条件见各票/章节】\n"
                "不自信点：题材轮动、竞价和消息面可能改变排序，非确定性预测。\n\n" + txt)

    def _save():
        sf.parent.mkdir(parents=True, exist_ok=True)
        try:   # 合并 finalize 写的 generator/card 字段，避免旧 st 覆盖
            cur = json.loads(sf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cur = {}
        # 11/11: mode/generator/card_count 等由 ZP.finalize 写；旧 st 不能覆盖，否则 LLM 卡会显示 mechanical
        keep = {k: v for k, v in st.items()
                if k not in ("mode", "generator", "card_count", "unique_count", "card_file", "llm")}
        cur.update(keep)
        sf.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
        st.clear()
        st.update(cur)

    # 1) 已收到截图 → LLM 推荐（11/9 晚用户批；11/12 用户令：触发时间保持 20:00，路径/分组已修）
    if snaps and not st.get("recommend_at") and hm >= "20:00":
        txt = None
        try:
            if c.can_llm() and plan is not None:
                txt, _meta, plan = ZP.generate_card_text(c.d.isoformat(), use_llm=True, plan=plan)
        except Exception as e:   # noqa: BLE001
            log(f"  zixuan LLM 失败 {e!r}")
        if not txt:
            if hm >= "23:00":   # 23:00 才允许机械兜底；之前失败等下一轮重试 LLM
                txt = mechanical_txt or _zixuan_mechanical(c.d)
            else:
                log("  zixuan LLM 失败，留到 23:00 重试")
                return "LLM 失败，等 23:00 重试"
        try:
            r = _wx_send().send(_push_text(txt), src="check_md_zixuan", wait=300, verbose=False)
        except Exception as e:   # noqa: BLE001
            return f"推荐推送失败: {e!r}"
        if r != "ok":
            return f"推荐推送失败: {r}"
        st["recommend_at"] = dt.datetime.now().isoformat(timespec="seconds")
        st["done"] = True
        _save()
        return f"推荐已推送（{len(snaps)} 张截图，{st.get('generator') or st.get('mode')}）"
    # 2) 20:00 后 → 推请求（每轮只推一次；11/9 用户令：不管之前有没有给过，20:00 都先问一次）
    if hm >= "20:00" and not st.get("request_at") and not st.get("recommend_at"):
        try:
            r = _wx_send().send("今晚自选计划：请发《自选》标签页截图（发完按概念/情绪龙头/重点关注出 T+1 推荐）；23:00 前没收到就出机械版。",
                                src="check_md_zixuan", wait=300, verbose=False)
        except Exception as e:  # noqa: BLE001
            return f"请求推送失败: {e!r}"
        if r != "ok":
            return f"请求推送失败: {r}"
        st["request_at"] = hm
        _save()
        return f"{hm} 已推自选截图请求"
    # 3) 23:00 后还没收到 → LLM 优先，失败才机械版（11/11 用户令: 兜底也应该是 LLM 版）
    if hm >= "23:00" and not st.get("recommend_at"):
        txt = None
        try:
            if c.can_llm() and plan is not None:
                txt, _meta, plan = ZP.generate_card_text(c.d.isoformat(), use_llm=True, plan=plan)
        except Exception as e:  # noqa: BLE001
            log(f"  zixuan 23:00 LLM 失败 {e!r}")
        if not txt:
            txt = mechanical_txt or _zixuan_mechanical(c.d)
        try:
            r = _wx_send().send(_push_text(txt), src="check_md_zixuan", wait=300, verbose=False)
        except Exception as e:  # noqa: BLE001
            return f"23:00 自选推送失败: {e!r}"
        if r != "ok":
            return f"23:00 自选推送失败: {r}"
        st.update(recommend_at=dt.datetime.now().isoformat(timespec="seconds"), done=True)
        _save()
        return f"23:00 已推送（{st.get('generator') or st.get('mode') or 'llm'}）"
    return f"等待中(截图 {len(snaps)} 张, 当前 {hm})"


def step_lhb_backfill(d, dry):
    """龙虎榜历史回填(倒序 新→旧, 到 2025-01-07 补完后每晚只剩秒级空转): 只在 00:00 收尾轮调; 硬超时=到 06:55"""
    cmd = ["node", "scripts/services/lhb/internal/backfill_lhb.mjs", "--from", LHB_BACKFILL_FROM, "--to", d.isoformat(),
           "--max-days", str(LHB_BACKFILL_MAX_DAYS), "--write", "--until", LHB_BACKFILL_UNTIL, "--gap", "10"]
    if dry:
        return "dry: 将跑 " + " ".join(cmd[1:])
    now = dt.datetime.now()
    hard = now.replace(hour=6, minute=55, second=0, microsecond=0)
    if now >= hard:
        return "跳过(已过 06:55)"
    rc, out = run(cmd, f"龙虎榜回填 --max-days {LHB_BACKFILL_MAX_DAYS}", int((hard - now).total_seconds()))
    j = _json_tail(out)
    if not j:
        return f"失败(exit {rc}, 无 JSON 输出)"
    return (f"{'完成' if rc == 0 else '失败' if rc == 1 else '反爬中止'}: {j.get('stop')}; 真抓 {j.get('fetched')} 天, 请求 {j.get('requests')} 次, "
            f"写 md {j.get('md_written')}, 无复盘只存json {len(j.get('no_fupan', []))}, 失败 {len(j.get('failed', []))}, 余 {j.get('remaining')} 天, "
            f"{j.get('secs')}s, push2 金丝雀 {'正常' if j.get('canary_end') else '异常'}")


def step_slot_weekly(date_arg, dry):
    """A9 时段周检: 链 sys_job 时段 vs 真人出手时段, 产物 scripts/paperline/vendor/reports/slot_weekly_<yyyyMMdd>.md; 出口 4=有错配(提醒, 不算失败)"""
    if not OLD_PAPER_ON():   # OLD_PAPER 旧导师链时段周检(paperChainHandler 已停)
        msg = "跳过(旧导师链已停, OLD_PAPER=0)"
    elif dt.date.today().weekday() < 5:
        msg = "跳过(只在周六/周日跑)"
    else:
        cmd = [PY, "-X", "utf8", "scripts/paperline/vendor/slot_weekly.py"] + (["--date", date_arg] if date_arg else []) + (["--dry"] if dry else [])
        rc, out = run(cmd, "时段周检 slot_weekly" + (" --dry" if dry else ""), 600)
        j = _json_tail(out)
        if rc in (0, 4) and "error" not in j:
            msg = f"完成(错配 {len(j.get('mismatch') or [])} 条链: {','.join(j.get('mismatch') or []) or '无'}; {j.get('report') or 'dry 未落盘'})"
        else:
            msg = f"失败(exit {rc}: {j.get('error', '')[:120]})"
    log(f"[slot_weekly] → {msg}")
    return msg


def step_index_pit(date_arg, dry):
    """A7(10/17): 指数成分/行业时点表动态更新(scripts/services/market/internal/index_rebalance.py run; 零 token): 电报调样事件/日历/周六对账命中才刷新, 增量写库"""
    cmd = [PY, "-X", "utf8", "scripts/services/market/internal/index_rebalance.py", "run"] + (["--date", date_arg] if date_arg else []) + (["--dry"] if dry else [])
    rc, out = run(cmd, "指数时点表 index_pit" + (" --dry" if dry else ""), 3600)
    j = _json_tail(out)
    msg = (("刷新完成" if j.get("due") else "今天不用刷新") + (f"({'; '.join(j.get('why') or [])[:120]})" if j.get("why") else "")
           + ("; 部分源失败/部分指数冻结未更新(如国证), 其余已更新, 看日志" if j.get("rc") == 4 else "; 变动超 20% 请看日志" if rc == 4 else "")) if rc in (0, 4) else f"失败(exit {rc})"
    log(f"[index_pit] → {msg}")
    return msg


def expect_next_day(d):
    """watch_seed / expect 要的下一交易日"""
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "paperline" / "tools"))
        import expect as EXP
        return EXP.next_day(d.isoformat())
    except Exception:   # noqa: BLE001
        return (d + dt.timedelta(days=1)).isoformat()


def push_summary(d, summary, rv, hj):
    """check md 总结微信(10/24 用户): 每天只推 1 条 —— 当天最后一轮(23:00 后)跑完时; 复活写在这里; 导师写 "<中文名>skill: …" """
    if dt.datetime.now().hour < 23 or d != dt.date.today():
        return
    sf = ROOT / "scripts" / "services" / "document" / "md" / "logs" / "check_md_state.json"
    try:
        st = json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if (st.get("summary_pushed") or "") == d.isoformat():
        return
    NAME = {"cls": "财联社", "up": "三位 UP sum / distill", "tzzb_sum": "投资账本 sum", "tzzb_distill": "投资账本蒸馏", "fage": "发哥核销", "lhb": "龙虎榜",
            "cases_auto": "导师逐笔事件库", "ontology": "事件本体", "pattern_bt": "近期规律回测", "telegraph": "电报次日", "strong_next": "强势股次日库"}
    L = [f"check md 总结 {d.isoformat()}"]
    for k, nm in NAME.items():
        if k in summary:
            L.append(f"- {nm}: {str(summary[k])[:60]}")
    if summary.get("tail_failed"):
        L.append(f"- 失败的步骤: {', '.join(summary['tail_failed'])}")
    L.append(f"- 采集健康: 红 {hj.get('red', '?')} / 黄 {hj.get('yellow', '?')}")
    for x in rv.get("revived") or []:
        L.append(f"- 复活 {x['name']}: 账本恢复更新(最新净值 {x['nav'][5:]}, 停更时停在 {x['was'][4:6]}-{x['was'][6:]}); 明天盘前选人按近 20 日收益重新判")
    if rv.get("stale_all"):
        L.append(f"- 停更中: {'、'.join(rv['stale_all'])}")
    try:   # 11/5 用户令: 自选整理建议随每日对账一起发(零 token, 读 watchlist_user.json + theme_tree + 当日行情)
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
        import watchlist_sort as WS
        wtxt = WS.render(WS.suggest(d.isoformat()))
        if wtxt:
            L.append("")
            L += wtxt.splitlines()
    except Exception as e:   # noqa: BLE001 — 建议失败不影响主总结
        log(f"[watchlist_sort] 失败 {e!r}")
    sys.path.insert(0, str(ROOT / "scripts" / "utils" / "hermes"))
    import wx_send
    wx_send.send("\n".join(L), src="check_md_summary", wait=300, verbose=False)
    try:
        import candidates_daily as CD
        CD.push(d.isoformat(), top=5)   # 候选独立一条，避免混在长总结里被忽略
    except Exception as e:   # noqa: BLE001
        log(f"[candidates_push] 失败 {e!r}")
    st["summary_pushed"] = d.isoformat()
    sf.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    global LOG_FH
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--deadline")
    ap.add_argument("--only")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    # 10/17 A9: 时段周检(零 token, 只读; 只在周六/周日跑) — 周末非交易日, 必须在交易日判定之前处理; 不占单实例锁
    if a.only and "slot_weekly" in a.only.split(","):
        rest = [x for x in a.only.split(",") if x != "slot_weekly"]
        sw = step_slot_weekly(a.date, a.dry)
        if not rest:
            print("JSON:" + json.dumps({"slot_weekly": sw}, ensure_ascii=False))
            return 1 if sw.startswith("失败") else 0
        a.only = ",".join(rest)
    # 10/17 A7: 指数时点表(交易日看调样事件/日历, 周六对账) — 不看交易日, 不占单实例锁
    if a.only and "index_pit" in a.only.split(","):
        rest = [x for x in a.only.split(",") if x != "index_pit"]
        ip = step_index_pit(a.date, a.dry)
        if not rest:
            print("JSON:" + json.dumps({"index_pit": ip}, ensure_ascii=False))
            return 1 if ip.startswith("失败") else 0
        a.only = ",".join(rest)
    b = _bb()
    d, off = target_date(a.date, b)
    eve_run_date = None
    if off:
        last = prev_trading_day(d, b)
        if is_eve_of_next_trade(last, d, b):
            # 11/13 用户令: 自选卡在下个交易日前一晚跑（周日晚 / 节假日前夜）；只跑 zixuan
            eve_run_date, d = d, last
        else:
            print(f"{d} 非交易日, 不做 check md")
            print("JSON:" + json.dumps({"date": d.isoformat(), "skip": "非交易日"}, ensure_ascii=False))
            return 0
    morning = dt.datetime.now().hour < 9
    deadline = a.deadline or ("07:45" if morning else None)

    # 单实例: 上一轮没跑完, 本轮直接退出(不排队, 下一轮会接上)
    # 10/17 审计 Q-2: 原来先 exists 再 write 不是原子的, 16:40/17:40 lhb 与 review07 同分钟起会双双拿到锁 → 改 O_EXCL 原子创建, 持有者已死才清掉重试
    import psutil
    for _try in range(2):
        try:
            fd = os.open(str(LOCK_F), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                pid = int(LOCK_F.read_text().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            # pid 还没写进去(对方刚建锁)也算在跑; 只有 pid 已死, 或空锁放了超过 60 秒, 才算残留
            stale = (pid and not psutil.pid_exists(pid)) or (not pid and time.time() - LOCK_F.stat().st_mtime > 60 if LOCK_F.exists() else True)
            if not stale or _try:
                print(f"上一轮 check md 还在跑(pid {pid}), 本轮跳过")
                print("JSON:" + json.dumps({"date": d.isoformat(), "skip": "上一轮在跑"}, ensure_ascii=False))
                return 0
            LOCK_F.unlink(missing_ok=True)   # 持有者已死: 清掉再抢一次
    LOG_FH = open(LOG_DIR / f"check_md_{d.isoformat()}.log", "a", encoding="utf-8")
    try:
        only = set(a.only.split(",")) if a.only else None
        # 10/17 A14①: 全量轮 / --only postclose / --only 里同时点了 ≥2 个盘后步 → 三步的 LLM 活合成 1 个会话; 单点一步(--only cls)=照旧单独跑
        # 10/17 晚: 合成默认关(用户问"之前 3 个是为了什么"——三步本来就是串行, 合成省 2 次开头费但后面背前面的上下文、一个坏了连坐;
        #   在省钱被证实前回到三步各自独立的会话); 要试合成: --only postclose
        batch = only is not None and "postclose" in only
        if only is not None and batch:
            only = only | ({"postclose"} | (set(POSTCLOSE_STEPS) if "postclose" in only else set()))
        state = load_state()
        if eve_run_date:
            c = Ctx(d, deadline, a.dry, False, run_date=eve_run_date)
            log(f"===== 自选卡(下个交易日前夜 {eve_run_date}, 数据日 {d}) 开始 =====")
            if not c.md.exists():
                log(f"md 不存在: {c.md}, 自选卡跳过")
                print("JSON:" + json.dumps({"date": d.isoformat(), "skip": "md 不存在"}, ensure_ascii=False))
                return 0
            c.results["zixuan"] = step_zixuan(c, state)
            log(f"[zixuan] → {c.results['zixuan']}")
            failed = [f"{d}:zixuan"] if "失败" in c.results["zixuan"] else []
            summary = {d.isoformat(): c.results}
            log(f"===== 本轮结束: {json.dumps(summary, ensure_ascii=False)} =====")
            print("JSON:" + json.dumps(summary, ensure_ascii=False))
            return 1 if failed else 0
        days = [d] if a.date else [x for x in (prev_trading_day(d, b), d) if x.isoformat() >= CATCHUP_SINCE]
        summary, failed = {}, []
        for day in days:
            c = Ctx(day, deadline, a.dry, batch)
            tag = "上一交易日遗留" if day != d else "今天"
            log(f"===== check md {day}({tag}) 开始(截止 {deadline or '不限'}{', dry' if a.dry else ''}) =====")
            if not c.md.exists():
                log(f"md 不存在: {c.md}(Java 交易日 md 生成任务没跑?), 跳过这一天")
                summary[day.isoformat()] = {"skip": "md 不存在"}
                continue
            # 10/17 A14①: fage 提到 tzzb_distill 之前(两者无依赖), 让 cls/tzzb 推测层/fage 在 postclose 合成; tzzb_distill 仍在推测层之后
            steps = [("cls", lambda: step_cls(c, state)), ("lhb", lambda: step_lhb(c, state)),
                     ("ztpool", lambda: step_ztpool(c, state)), ("cb_auction", lambda: step_cb_auction(c, state)), ("up", lambda: step_up(c, b)),
                     ("tzzb_sum", lambda: step_tzzb_sum(c)), ("fage", lambda: step_fage(c)),
                     ("postclose", lambda: step_postclose(c)),
                     ("tzzb_distill", lambda: step_tzzb_distill(c, state, morning)),
                     ("review07", lambda: step_review07(c, state)),
                     ("leg_verify", lambda: step_leg_verify(c, state)), ("zixuan", lambda: step_zixuan(c, state)),
                     ("stance", lambda: step_stance(c, state)), ("pool_signal", lambda: step_pool_signal(c, state))]
            if not batch:
                steps = [s for s in steps if s[0] != "postclose"]
            if day != d:   # 遗留日: UP 步由今天那天的 3 天窗口一并覆盖, 不重复扫; 自选卡只跑目标日(11/13)
                steps = [s for s in steps if s[0] not in ("up", "zixuan")]
            for name, fn in steps:
                if only and name not in only:
                    continue
                log(f"[{name}]")
                try:
                    c.results[name] = fn()
                except Exception as e:  # noqa: BLE001  单步异常不拖垮整轮
                    c.results[name] = f"失败(异常: {e})"
                log(f"[{name}] → {c.results[name]}")
            failed += [f"{day}:{k}" for k, v in c.results.items() if "失败" in v]
            summary[day.isoformat()] = c.results
        # 10/13 晚: 链改造 F 已上线——导师画像被蒸馏改动后, 画像目录(profile_index.md)要跟着补标注; 脚本增量(只标改过的节, 没改=零成本)
        if (not only or "profile_index" in only) and not a.dry:
            dl_ok = not deadline or dt.datetime.now().strftime("%H:%M") < deadline
            if dl_ok:
                log("[profile_index]")
                rc, out = run([PY, "-X", "utf8", "scripts/services/document/md/gen_profile_index.py", "--all"], "画像目录增量更新(F)", 1800)
                summary["profile_index"] = "完成" if rc == 0 else "失败(旧目录保留, 驱动器会跳过改过的节)"
                log(f"[profile_index] → {summary['profile_index']}")
        # 10/14 用户令: 龙虎榜历史回填只在 00:00 收尾轮末尾跑(不跟 18:00~23:00 抢), 06:40 后不开新日, 07:00 前必停(0915 链 07:50)
        if (not only or "lhb_backfill" in only) and not a.date and dt.datetime.now().hour < 6:
            log("[lhb_backfill]")
            summary["lhb_backfill"] = step_lhb_backfill(d, a.dry)
            log(f"[lhb_backfill] → {summary['lhb_backfill']}")
            # 11/4 用户批: K线页帧 30 天自动物理删除(保留帧供看图沉淀, 但必须有清理)
            if not a.dry:
                rc_cf, out_cf = run([PY, "-X", "utf8", "scripts/services/document/bilibili/process_video.py", "--cleanup-frames", "30"], "K线页帧 30 天清理", 120)
                summary["frames_cleanup"] = (out_cf or "").strip().splitlines()[-1] if rc_cf == 0 and out_cf else "完成"
        # 10/16 用户发现: report.html 15:05 由 matcher EOD 生成时 tzzb 当天净值还没抓(15:10~23:10 陆续到), "相对导师真人"口径缺当天
        #  → 每轮 check md 末尾重生成一次(零 token, 读本地账本+tzzb)
        if (not only or "report" in only) and not a.dry and OLD_PAPER_ON():   # OLD_PAPER
            rc_p, _ = run(["node", "scripts/paperline/vendor/report.mjs"], "paper 报告重生成(带当天导师真人净值)", 300)
            summary["report"] = "完成" if rc_p == 0 else "失败"
        # 10/16 用户令: 全市场期货每日收盘后存档(零 token, 1 次请求; 盘中由 facts/live_watch 现场拉)
        if (not only or "futures" in only) and not a.dry:
            rc_f, _ = run(["node", "scripts/services/market/quotes/futures.mjs", "--write", "--date", d.isoformat()], "期货存档", 120)
            summary["futures"] = "完成" if rc_f == 0 else "失败"
        # 10/16 晚用户令 B8: paper skill 权重初版直接上线(零 token; 先重算拟人度累计, 再算权重; 日报读最新一份)
        if (not only or "weights" in only) and not a.dry:
            if OLD_PAPER_ON():   # OLD_PAPER
                run([PY, "-X", "utf8", "scripts/paperline/vendor/mimicry_score.py", "--since", "2026-10-08", "--quiet"], "拟人度累计重算", 1800)
                rc_w, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/skill_weights.py", "--date", d.isoformat()], "skill 权重(初版)", 1800)
                summary["weights"] = "完成" if rc_w == 0 else "失败"
                # 10/16 晚 B6: 反思回注触发判定(连续偏离/回撤; 驱动器次日读 reflection/<日>.json, 开关 CHAIN_REFLECT_TRIGGER)
                rc_rt, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/reflect_trigger.py", "--date", d.isoformat()], "反思回注触发判定", 900)
                summary["reflect_trigger"] = "完成" if rc_rt == 0 else "失败"
                # 10/17 ② 决策质量产物(时段预算/T 法/相似市况/规则标注/override 锁层; 零 token ~17s): 给下一交易日用; 各功能开关在 chain_flags.txt
                try:
                    hol, nx = b.load_holidays(), d + dt.timedelta(days=1)
                    while b.is_off_day(nx, hol):
                        nx += dt.timedelta(days=1)
                    rc_q, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/quality_daily.py", "--date", nx.isoformat()], f"决策质量产物({nx})", 600)
                    summary["quality_daily"] = "完成" if rc_q == 0 else "失败"
                except Exception as e:   # noqa: BLE001
                    summary["quality_daily"] = f"失败({e})"
            # 10/16 晚 B11: 画像版本评估(只告警, 绝不回滚)
            run([PY, "-X", "utf8", "scripts/services/mentor/skills_ver/persona_versions.py", "check", "--until", d.isoformat()], "画像版本评估", 600)
        # 10/16 晚用户批: 全市场开盘前 15 分钟分时(研究导师选股的竞价/开盘特征, 往后每天攒; 幂等, 当日已做=秒退; 约 10~15 分钟, 通达信)
        if (not only or "open15" in only) and not a.dry:
            rc_o, out_o = run([PY, "-X", "utf8", "scripts/services/market/internal/collect_open15.py"], "全市场开盘 15 分钟分时", 3600)
            summary["open15"] = ("完成" if rc_o == 0 else "失败") + f"({(out_o or '').strip().splitlines()[-1][:80] if (out_o or '').strip() else ''})"
        # 10/15 用户令: 持仓票的关联妖股每天收盘后重挑(零 token; live_watch 次日开盘读最新一份)
        if (not only or "related" in only) and not a.dry:
            rc_y, _ = run(["node", "scripts/services/trade/dfcf/related_yao.mjs", "--date", d.isoformat()], "关联妖股", 900)
            if rc_y == 0:   # 10/15: 再并入"中军/资金惯性"联动股(行情库零请求, 如牧原→温氏/东瑞股份)
                rc_y, _ = run([PY, "-X", "utf8", "scripts/services/trade/dfcf/related_inertia.py", "--date", d.isoformat()], "资金惯性联动股", 300)
            summary["related"] = "完成" if rc_y == 0 else "失败"
            log(f"[related] → {summary['related']}")
        # 10/15 用户令: B 线(导师真人) vs A 线(链) 对照全表; 15:05 微信日报时 tzzb 当天多半还没抓, 这里晚间重算一版(零 token)
        if (not only or "realvs" in only) and not a.dry and OLD_PAPER_ON():   # OLD_PAPER
            rc_r, _ = run(["node", "scripts/paperline/vendor/real_vs_chain.mjs", "--date", d.isoformat()], "真人对照表", 120)
            summary["realvs"] = f"scripts/paperline/vendor/real_vs_chain/{d.isoformat()}.md" if rc_r == 0 else "失败"
            log(f"[realvs] → {summary['realvs']}")
        # 10/18 审计④ R10(用户批): 统计基线模拟账户每天跑一次(零 token, 纯统计"笨办法跟单"), 攒"LLM 链比基线强多少"的对比数据;
        #   10/16 只跑过一次就没再跑。注意口径: 链能看到基线建议, 所以对比的是"LLM+基线提示 比 基线多出来多少"
        if (not only or "baseline" in only) and not a.dry and dt.datetime.now().hour >= 16 and OLD_PAPER_ON():   # OLD_PAPER
            st_bl = state.setdefault(d.isoformat(), {})
            if not (st_bl.get("baseline_books") or {}).get("ok"):
                rc_b, out_b = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/mentor_model.py", "--baseline-books", "--since", "2026-10-08", "--until", d.isoformat()], "统计基线模拟账户", 1800)
                st_bl["baseline_books"] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "ok": rc_b == 0}
                save_state(state)
                summary["baseline_books"] = "完成" if rc_b == 0 else "失败"
            if not (st_bl.get("baseline_timing") or {}).get("ok"):   # 10/21 晚: 时机版(按导师典型日内买 / 卖位置成交, BLT-<导师>), 和开盘版并排
                rc_t, _ = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/mentor_model.py", "--baseline-books", "--timing", "--since", "2026-10-08", "--until", d.isoformat()], "统计基线模拟账户(时机版)", 1800)
                st_bl["baseline_timing"] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "ok": rc_t == 0}
                save_state(state)
                summary["baseline_timing"] = "完成" if rc_t == 0 else "失败"
            # 10/22 凌晨(用户看 report.html): 新 paper 模拟账 + 两版统计基线导出成账本格式 → 重出 report.html, 和导师链 / 导师真人同图比
            rc_x, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/books_ext.py"], "新 paper / 统计基线 导出到报告", 120)
            if rc_x == 0:
                # 10/20: 拟人度第三条基线"导师行为统计先验"读 BL-*.json; 10/22: 也算新 paper / 时机版基线(books_ext) → 基线和导出更新后重算, 再出报告
                run([PY, "-X", "utf8", "scripts/paperline/vendor/mimicry_score.py", "--since", "2026-10-08", "--quiet"], "拟人度累计重算(含模型基线 / 新 paper)", 1800)
                run(["node", "scripts/paperline/vendor/report.mjs"], "重出 report.html(含新 paper / 统计基线)", 300)
        # 10/16 晚 一-9: 混合账本(mix_plans.py)盘中跟单 + 收盘学习; 只在显式 --only mix / mix_learn 时跑(sys_job 每 5 分钟 + 15:25 各一条)
        if only and "mix" in only and not a.dry:
            # 10/18 晚 P3: 盘口五档快照采集器(新浪, 不占腾讯额度)没在跑就后台拉起(无窗口); 挂了下一轮自动重拉
            run([PY, "-X", "utf8", "scripts/services/market/internal/collect_book.py", "--ensure"], "盘口快照采集", 60)
            # 11/4 用户批: 盘中动态扩池(实时涨停池→拓扑邻居→采集池), 票一涨停就进, 不等午间
            run([PY, "-X", "utf8", "scripts/services/market/internal/noon_expand_pool.py", "--date", d.isoformat()], "盘中拓扑扩池(涨停→邻居)", 60)
            # 10/25 用户令删 paper v1 / v2: v2 策略执行器全体拉起(EXEC_FLEET=0 早已关)和 v1 "零成本影子"(trigger_stats --ensure, 没有开关, 每天 09:20 起照跑)都不再拉
            # run([PY, "-X", "utf8", "scripts/paperline/vendor/exec_fleet_v2.py", "--ensure"], "新 paper 策略执行器全体拉起(10/22 起 15 位导师)", 60)   # 10/21 晚用户令
            if _flag("LIVE_RUNTIME", "liveline").strip().lower() == "v1":
                run([PY, "-X", "utf8", "scripts/paperline/fleet.py", "--ensure"], "旧 live/paper 总控拉起(LIVE_RUNTIME=v1)", 60)
            else:
                run([PY, "-X", "utf8", "scripts/services/liveline/runtime/runtime.py", "--ensure"], "live v2 机械 runtime 拉起 / 崩溃重拉", 60)
            run([PY, "-X", "utf8", "scripts/services/market/internal/minute_live.py", "--ensure"], "盘中实时 1/5 分钟线(由 3 秒盘口合成, 零请求)", 60)   # 10/21 用户令
            run([PY, "-X", "utf8", "scripts/services/market/internal/collect_panel.py", "--ensure"], "多指数面板采集(日经/KOSPI/A50/小纳指/上证/中证2000/创业板/恒生科技)", 60)   # 10/20 用户定
            run([PY, "-X", "utf8", "scripts/services/market/internal/open_live.py", "--ensure"], "开盘实况(09:14~14:57 机械市况判定, 午休不判)", 60)   # 10/20 晚用户批; 10/21 晚全天化(时间闸在 open_live --ensure 里)
            # run([PY, "-X", "utf8", "scripts/paperline/vendor/trigger_stats.py", "--ensure"], "零成本影子(全天连续模拟盘的重定策略次数, 不下单)", 60)   # 10/21 凌晨用户批 D1
            if T_BOOKS_ON():   # 10/25 用户令: 中行 / 纳指 机械T、决策T、拿着不T对照全部停(开关 T_BOOKS=0)
                run([PY, "-X", "utf8", "scripts/paperline/vendor/t_event.py", "--ensure"], "决策T 事件驱动(纳指; 开关 T_EVENT)", 60)   # 10/20 晚用户批 TODO 一-2
            st_mix = state.setdefault(d.isoformat(), {}).setdefault("mix", {})
            # 10/19 用户定: 午间 12:00~13:00 体检一次 paper(空转 / 做T 底仓没建 / 单全被拒), 有问题推微信
            # 10/19 晚用户: 快速单要 LLM+机械 → 09:25 竞价定格后让 LLM 写开盘情景剧本(私有 order-skill/playbook.py), 后台起、不挡本轮
            _pb = ROOT / "scripts" / "dfcf" / "snapshots" / "order-skill" / "playbook.py"
            if OLD_PAPER_ON() and _pb.exists() and "0924" <= dt.datetime.now().strftime("%H%M") < "0932" and not st_mix.get("playbook"):
                subprocess.Popen([PY, "-X", "utf8", str(ROOT / "scripts" / "dfcf" / "snapshots" / "order-skill" / "playbook_wait.py"), "--date", d.isoformat()],
                                 cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0))
                st_mix["playbook"] = {"at": dt.datetime.now().isoformat(timespec="seconds")}
            if OLD_PAPER_ON() and "1200" <= dt.datetime.now().strftime("%H%M") < "1300" and not st_mix.get("idle_check"):   # OLD_PAPER
                rc_i, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/paper_idle_check.py", "--date", d.isoformat(), "--push"], "paper 午间体检", 420)
                st_mix["idle_check"] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "rc": rc_i}
            import manual_backfill as _mb   # noqa: PLC0415  (UP 步已把 backfill_bilibili 加进 path)
            cur = _mb.db().cursor()
            cur.execute("select job_handler_param, cron_expression from sys_job where job_handler_name='paperChainHandler' and status=0 and is_deleted=0" + ("" if OLD_PAPER_ON() else " and 1=0"))   # OLD_PAPER 混合账本(旧导师链)
            fire = {}   # 时段 → 实际触发 HHMM(取 cron 的时:分, 多条取最早)
            for p, cr in cur.fetchall():
                s = (p or "").split(":")[-1]
                if not s.isdigit():
                    continue
                try:
                    _, mi, hh = (cr or "").split()[:3]
                    hm = f"{int(hh):02d}{int(mi):02d}"
                except ValueError:
                    hm = s
                fire[s] = min(fire.get(s, hm), hm)
            slots = sorted(fire)
            now_hm = dt.datetime.now().strftime("%H%M")
            due = []
            for s in slots:
                # 10/17 审计 Q-3: 原来按时段名+15 分钟, 1455 时段实际 14:35 触发却算成 15:10 就绪, 而 mix 只跑到 14:55 → 永远吃不到; 改按实际触发时刻+15
                ready = "0918" if s == "0915" else (dt.datetime.strptime(fire[s], "%H%M") + dt.timedelta(minutes=15)).strftime("%H%M")
                if ready <= now_hm and s not in st_mix:
                    due.append(s)
            res = []
            for s in due[-2:]:   # 只补最近两个到点的时段(漏掉的更早时段已过时, 不补)
                rc_m, out_m = run([PY, "-X", "utf8", "scripts/paperline/vendor/mix_plans.py", "--date", d.isoformat(), "--slot", s], f"混合账本 {s}", 600)
                st_mix[s] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "rc": rc_m}
                res.append(f"{s}:{'ok' if rc_m == 0 else rc_m}")
            for s in due[:-2]:
                st_mix[s] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "rc": "skip(过时)"}
            save_state(state)
            summary["mix"] = ", ".join(res) or "无到点时段"
            # 10/18 晚: 做T 两本(A-tbank 中行 / A-tndq 纳指ETF 159941)搭混合账本的 5 分钟车; 幂等(早盘挂单一次 / 14:45 收口一次)
            if T_BOOKS_ON():   # 10/25 用户令: 中行 / 纳指 做T(机械 / 决策 / 波段 / 对照)全停, 开关 T_BOOKS
                rc_t, out_t = run([PY, "-X", "utf8", "scripts/paperline/vendor/t_bot.py", "--tick", "--date", d.isoformat()], "做T 账本", 180)
                summary["t_bot"] = "ok" if rc_t == 0 else "失败"
                # 10/18 晚: 决策 T 两本(A-dbank / A-dndq, 花 token; 时段 0915/0933/1033/1303/1433 + 14:45 机械收口; 幂等, 到点才调模型)
                rc_d, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/t_decide.py", "--tick", "--date", d.isoformat()], "决策T 账本", 900)
                summary["t_decide"] = "ok" if rc_d == 0 else "失败"
                # 10/20 用户定"今天先让 paper 有数据": 波段T 四本(A-sbank/A-sndq 机械零 token; A-wbank/A-wndq 决策 0935/1435 各一次; 14:45 收口; 幂等)
                rc_s, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/t_swing.py", "--tick", "--date", d.isoformat()], "波段T 账本", 600)
                summary["t_swing"] = "ok" if rc_s == 0 else "失败"
        if only and "mix_learn" in only and not a.dry and OLD_PAPER_ON():   # OLD_PAPER
            rc_l, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/mix_plans.py", "--learn", "--date", d.isoformat()], "混合账本收盘学习", 600)
            summary["mix_learn"] = "完成" if rc_l == 0 else "失败"
        # 10/17 晚用户批: 规则时间状态(建立 / 最后验证 / 活跃·待复核·已否定) 机械补齐 + 刷新, 再重建规则索引(零 token, 秒级)
        if (not only or "persona_snap" in only) and not a.dry:
            rc_ts, out_ts = run([PY, "-X", "utf8", "scripts/services/document/md/rule_time_state.py", "--all", "--write"], "规则时间状态", 300)
            import ast   # noqa: PLC0415
            for ln in (out_ts or "").splitlines():
                mm = re.match(r"^(\S+): (\{.*\})$", ln.strip())
                try:
                    r_ = ast.literal_eval(mm.group(2)) if mm else {}
                except (ValueError, SyntaxError):
                    r_ = {}
                if r_.get("新增") or r_.get("刷新"):
                    run(["node", "scripts/services/document/md/gen_rules_index.mjs", "--skill", mm.group(1)], f"规则索引 {mm.group(1)}", 120)
            # 10/26 用户批: rules.md 只留规则本身, 蒸馏新写进去的 竞争假设 / 证伪条件 / 反例 / 登记后样本 挪到 persona/rule_log.md(幂等, 零 token)
            run([PY, "-X", "utf8", "scripts/services/document/md/rules_split_log.py"], "规则核销记录挪到 rule_log.md", 120)
            run([PY, "-X", "utf8", "scripts/services/liveline/internal/open_class.py"], "开盘情境统计(竞价路径 → 当天走法)", 900)   # 10/26: 必查「开盘情境」用
            # 10/26 晚用户令: 明日备案(项目整合视角: 情绪聚焦 / 流转 / 明日聚焦题材 + 梯队 + 题材套利债 → 候选池「备案·题材」+ 01 一节); 要 md 涨停分析已写完
            run([PY, "-X", "utf8", "scripts/paperline/tools/expect.py", "--date", d.isoformat()], "明日备案(题材聚焦 + 套利债 → 候选池)", 300)
            # 10/27 晚用户: 明日种子池(续板 / 断板观察 / 字辈) + 投资账本候选 每天跟着 check md 一起出; 明日预案要把种子池读进去(expect.py 读 watch_seed.json)
            if (ROOT / "scripts" / "services" / "liveline" / "internal" / "watch_seed.py").exists():
                rc_ws, _ = run([PY, "-X", "utf8", "scripts/services/liveline/internal/watch_seed.py", "--date", expect_next_day(d)], "明日种子池(watch_seed)", 300)
                summary["watch_seed"] = "完成" if rc_ws == 0 else "失败"
                run([PY, "-X", "utf8", "scripts/paperline/tools/expect.py", "--date", d.isoformat()], "明日预案(补种子池 / 大消费次簇)", 300)
            rc_cd, _ = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/candidates_daily.py", "--date", d.isoformat()], "投资账本推荐(候选导师)", 300)
            summary["mentor_cand"] = "完成" if rc_cd == 0 else "失败"
            # 10/22 晚用户令: 不论 rules.md 多大(bank / nasdaq 只有几 KB)都要有索引, 将来量级会很大; rules.md 比索引新 / 没索引 → 重建
            for sk_dir in sorted((ROOT / "skills").glob("*-skill")):
                rp, ip = sk_dir / "persona" / "rules.md", sk_dir / "persona" / "rules_index.md"
                if rp.exists() and (not ip.exists() or rp.stat().st_mtime > ip.stat().st_mtime) \
                        and re.search(r"^(#{3,4} [A-Z]+\d+ |- \*\*[A-Z]+\d+ )", rp.read_text(encoding="utf-8", errors="replace"), re.M):   # 10/29: 还没有编号规则的(发哥 persona 是分节体 / 神枪手骨架没蒸馏)跳过, 原来每轮报 ✗
                    run(["node", "scripts/services/document/md/gen_rules_index.mjs", "--skill", sk_dir.name[:-6]], f"规则索引(补) {sk_dir.name[:-6]}", 120)
                cp, cip = sk_dir / "persona" / "cases.md", sk_dir / "persona" / "cases_index.md"
                if cp.exists() and (not cip.exists() or cp.stat().st_mtime > cip.stat().st_mtime):
                    run([PY, "-X", "utf8", "scripts/services/document/md/gen_cases_index.py", "--skill", sk_dir.name[:-6]], f"案例目录 {sk_dir.name[:-6]}", 60)
            summary["rule_time"] = "完成" if rc_ts == 0 else "失败"
            # 10/25 用户批: 强势股次日 / 事件本体 / 规律回测 / 计划核销 / 样例库 / 规则体检 / 来源检查 / U 节核销 挪到夜间重算(Quartz 04:00 nightlyRecalcHandler → scripts/services/document/md/nightly_recalc.py,
            #   tzzb 23:10 全部出齐、数据不会再变之后算; 兜底 05/06/07 点只重跑失败步骤); NIGHTLY_RECALC=0 回到晚间轮次里算(旧逻辑在下面 else 分支)
            nightly = (_flag("NIGHTLY_RECALC", "1") or "1") == "1"
            if dt.datetime.now().hour >= 22:   # 导师逐笔事件库 + 指纹: 00:00 的 tzzb 蒸馏要读 fingerprint.md 的"paper 偏离"块 → 晚间保留一次(夜间重算再按完整数据覆盖)
                rc_fp, _ = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/mentor_fingerprint.py", "--all"], "导师逐笔事件库(cases_auto)", 900)
                summary["cases_auto"] = "完成" if rc_fp == 0 else "失败"
                # 11/4 用户批: context_snapshot 每晚机械生成(市况/题材/个股状态, 不靠口述; replay_viewer 情境层才有数据)
                rc_cx, _ = run([PY, "-X", "utf8", "scripts/ontology/knowledge/build_context.py", "--date", d.isoformat()], "情境快照机械生成(context_snapshot)", 600)
                summary["context_snapshot"] = "完成" if rc_cx == 0 else "失败"
                # 10/29: 特征表没跟着日线更新 → 预测退回 v1(10/28 晚表只到 10/27); 画图前先重建
                run([r"C:/Users/admin/anaconda3/python.exe", "-X", "utf8", "scripts/services/kline/internal/scen_v2.py", "build"], "K 线 v2 特征表重建", 900)
                # 11/13: 族库依赖 feat.parquet；不重建会一直停在旧日期（signal/zixuan/focus 都在查它）
                run([r"C:/Users/admin/anaconda3/python.exe", "-X", "utf8", "scripts/services/kline/internal/shape_lib.py", "--k", "40"], "K线形态族重建(shape_lib)", 1200)
                rc_kl, _ = run([r"C:/Users/admin/anaconda3/python.exe", "-X", "utf8", "scripts/services/kline/internal/kline_inbox.py", "--all"], "K 线截图收件箱", 1800)
                summary["kline_resolve"] = "完成" if rc_kl == 0 else "失败"
                # 11/22 用户令: K 线学习跟随 check_md（不是独立夜间任务）；只读新增未读图，走全局 claude_call，单轮 ≤20 张/≤$3
                if not c.dry and c.can_llm():
                    rc_kll, _ = run([PY, "-X", "utf8", "scripts/services/kline/internal/kline_learn.py", "--date", d.isoformat()], "K 线 LLM 学习(新增未读图)", 1800)
                    summary["kline_learn"] = "完成" if rc_kll == 0 else f"失败(exit {rc_kll})"
                else:
                    summary["kline_learn"] = "跳过(LLM闸/截止)"
                run([r"C:/Users/admin/anaconda3/python.exe", "-X", "utf8", "scripts/services/kline/internal/kline_score.py"], "K 线预测核销(v2 / pa / 基线 + forecast_ledger)", 300)   # 10/28 晚用户令; 10/30 起内部同步写预测核销账本
                # 11/13: market-skill 统一语义层 + 规则索引 + K 线相似度数据准备（零 token）
                run([PY, "-X", "utf8", "scripts/services/market/internal/market_knowledge.py", "--build"], "market-skill 语义层重建", 180)
                run([PY, "-X", "utf8", "scripts/services/liveline/internal/rule_parser.py", "--build"], "规则索引重建", 180)
                if not only or "kline_similar" in only:
                    rc_ks, _ = run([PY, "-X", "utf8", "scripts/services/liveline/internal/kline_similar_daily.py",
                                    "--date", d.isoformat(), "--days", "20"], "K线相似度日更(分钟路径+四桶)", 2400)
                    summary["kline_similar"] = "完成" if rc_ks == 0 else f"失败(exit {rc_ks})"
                # 11/11: 特征表刚重建完，补跑前一日买入腿验证（step 列表里 21:5x 跑时 feat 无当日行 → matched 0）
                if not only or "leg_verify" in only:
                    summary["leg_verify_late"] = step_leg_verify(c, state)
            # 11/2 用户令: 高手情境样本库随 check md 每晚自动重建(新沉淀=样本库+五维检索; 旧 rules 只作历史/硬边界, 不再新增叙事规则)
            try:
                _leds = _load_ledgers()
                for _L in CM.filter_enabled(_leds):
                    _led = _L.get("skill") or _L.get("ledger") or _L.get("id")
                    if _led:
                        run([PY, "-X", "utf8", "scripts/services/mentor/internal/samples_build.py", "--ledger", _led], f"情境样本库 {_led}", 600)
                for _up in ("taoge", "qushitiange", "lubenyuan"):
                    run([PY, "-X", "utf8", "scripts/services/mentor/internal/up_samples_build.py", "--up", _up], f"UP 观点样本库 {_up}", 600)
            except Exception as e:   # noqa: BLE001
                log(f"[samples_build] 失败 {e!r}")
            if not nightly:
                # 10/22 晚用户批: 强势股次日溢价库(paper v3 必查用)跟着行情库日线走, 日线更新了才重建(约 40 秒, 只读行情库)
                rc_sn, _ = run([PY, "-X", "utf8", "scripts/paperline/tools/strong_next.py", "--build-if-stale"], "强势股次日溢价库", 600)
                summary["strong_next"] = "完成" if rc_sn == 0 else "失败"
                # 10/24 用户令(补材料沉淀): 导师逐笔事件库 cases_auto.jsonl + fingerprint.md 每晚重算(原来 10/17 后没人跑, 停在 10/16; 约 1 分钟, 零 token)
                # 必须在 tzzb 当天逐笔落库之后才有意义: 22 点后的轮次跑(23:10 最后一轮抓取后由 23:40 兜底轮再跑一次即覆盖)
                if dt.datetime.now().hour >= 22:
                    rc_on, _ = run([PY, "-X", "utf8", "scripts/ontology/core/build.py"], "事件本体重建(ontology.db)", 900)   # 10/24: 依赖 cases_auto / 强势股库 / 电报 / 分钟路径, 放在它们之后
                    summary["ontology"] = "完成" if rc_on == 0 else "失败"
                    # 10/24 用户令: 近期规律扫描的回测(第二天出现率 / 有没有预测力)每晚随分钟路径滚动重算; 约 1~2 分钟, 零 token
                    rc_ps = [run([PY, "-X", "utf8", "scripts/paperline/tools/pattern_scan.py", "--backtest", k], f"近期规律回测({k})", 900)[0] for k in ("cb", "stock")]
                    summary["pattern_bt"] = "完成" if not any(rc_ps) else "失败"
                    # 10/24 模块 9: 计划核销 + 你的决策日志(零 token; 导师逐笔入库之后跑); 前一交易日再补一次(当晚还没有"下一交易日"数据)
                    rc_pr, _ = run([PY, "-X", "utf8", "scripts/services/liveline/internal/plan_review.py", "--date", d.isoformat()], "计划核销(当天)", 600)
                    summary["plan_review"] = "完成" if rc_pr == 0 else "失败"
                    rc_ss, _ = run([PY, "-X", "utf8", "scripts/services/liveline/internal/skill_score.py", "--date", d.isoformat()], "skill 成绩(C 方案)", 900)   # 10/25: results/_live/<日>/review/skill_score.md
                    summary["skill_score"] = "完成" if rc_ss == 0 else "失败"
                    rc_re, _ = run([PY, "-X", "utf8", "scripts/services/mentor/skills_ver/rule_exam.py", "--skill", "zhiyingjuexin,liuyiqing,zuoshoudeirong,buchitudou0", "--days", "20"], "规则样本外拟人体检", 300)   # 10/26: docs/review/rule_exam_<日>.md
                    summary["rule_exam"] = "完成" if rc_re == 0 else "失败"
                    rc_sg, _ = run([PY, "-X", "utf8", "scripts/services/liveline/internal/session_growth.py", "--date", d.isoformat(), "--todo"], "会话体检(午后是否变贵变慢 → TODO)", 120)   # 10/25 用户: 周一结束 TODO 里要写清
                    summary["session_growth"] = "完成" if rc_sg == 0 else "失败"
                    try:
                        import sys as _s
                        _s.path.insert(0, str(ROOT / "scripts" / "paperline" / "tools"))
                        import watch_set as _WS
                        run([PY, "-X", "utf8", "scripts/services/liveline/internal/plan_review.py", "--date", _WS.prev_day(d.isoformat())], "计划核销(前一交易日补下一天)", 600)
                    except Exception as e:   # noqa: BLE001
                        log(f"[plan_review] 前一交易日补跑失败 {e!r}")
                    #   收件(OCR 约 5 秒一张, 限 2 线程; 盘中不跑)→ 续画未来 3 日 → 导师核销(账本有新逐笔就重拉, tzzb 蒸馏之后这一轮必然覆盖)→ 到期对答案写进 market-skill kline_cases.md(零 token; anaconda 环境)
                    # 10/25 用户批: 样例库(一次买入 = 一个样例; 正 / 负 / 平 / 待核 n, 每晚重算 = 待核天数 −1)+ 07 规则体检(按"依据"引用的规则编号归账, 可疑规则进 docs/review/rule_suspects.md 等你核销); 零 token
                    rc_sp, _ = run([PY, "-X", "utf8", "scripts/ontology/core/sample_lib.py", "build"], "样例库重算", 1800)
                    rc_rh, _ = run([PY, "-X", "utf8", "scripts/ontology/core/rule_health.py"], "规则体检", 600)
                    summary["samples"] = "完成" if rc_sp == 0 and rc_rh == 0 else "失败"
                    run([PY, "-X", "utf8", "scripts/services/document/md/rules_lint.py"], "rules.md 来源检查(沉淀分层 v2 代码闸)", 120)
                    run([PY, "-X", "utf8", "scripts/services/market/internal/user_found_check.py"], "market-skill 用户发现 U 节核销", 900)
            # 10/22 23:5x 用户令: 恢复加红电报每日累计(零 token) — 当天每轮重算(电报 / 分钟线晚上才齐), 漏的天补齐, 再重出"电报次日"累计表
            run([PY, "-X", "utf8", "scripts/test/telegraph_validate.py", "--date", d.isoformat()], "加红电报验证(当天)", 600)
            run([PY, "-X", "utf8", "scripts/test/telegraph_validate.py"], "加红电报验证(补漏)", 900)
            rc_tn, _ = run([PY, "-X", "utf8", "scripts/test/telegraph_nextday.py"], "电报次日累计表", 300)
            run([PY, "-X", "utf8", "scripts/test/telegraph_skill.py"], "电报 skill 规则重算(10/23 用户批)", 300)
            summary["telegraph"] = "完成" if rc_tn == 0 else "失败"
            run([PY, "-X", "utf8", "scripts/utils/lib/kimi_estimate.py", "--date", d.isoformat()], "kimi-k3.1-pro 口径用量估算", 120)   # 10/29 用户令
            # 10/28 晚: 市况分级(三层统计的「同市况」层) → 导师默认动作表(票型格, 取代 R39) → 买入侧体检(live 线为什么不买); 都零 token
            run([PY, "-X", "utf8", "scripts/services/market/internal/regime_day.py"], "市况分级 regime_day", 600)
            run([PY, "-X", "utf8", "scripts/services/market/internal/regime_intraday.py"], "大盘日内形态 regime_intraday(11/9 晚)", 300)
            for sk_ in ("liuyiqing", "zhiyingjuexin"):
                run([PY, "-X", "utf8", "scripts/services/mentor/skills_ver/default_table.py", "--skill", sk_], f"默认动作表 {sk_}", 600)
            if (ROOT / "results" / "_live" / d.isoformat()).exists():
                run([PY, "-X", "utf8", "scripts/services/review/internal/buy_audit.py", "--date", d.isoformat()], "买入侧体检", 300)
            # 10/28 晚用户令: 导师核对卡(芷影 2 + 刘忆青 2 + 桃哥 2)—— 19 点后、tzzb 当天逐笔和桃哥小节都有了才建; 建好后拉起后台 watch(一张一张推微信, 用户没回不推下一张)
            try:
                cj = ROOT / "results" / "_review" / d.isoformat() / "cards.json"
                if dt.datetime.now().hour >= 19 and d == dt.date.today() and not cj.exists():
                    ana = r"C:/Users/admin/anaconda3/python.exe"
                    rc_mc, _ = run([ana, "-X", "utf8", "scripts/services/review/internal/mentor_cards.py", "build", "--date", d.isoformat()], "导师核对卡(建)", 1200)
                    summary["mentor_cards"] = "完成" if rc_mc == 0 else "失败"
                    if rc_mc == 0 and cj.exists():
                        lg = open(ROOT / "scripts" / "temp" / f"mentor_cards_{d:%m%d}.log", "a", encoding="utf-8")
                        subprocess.Popen([ana, "-X", "utf8", "scripts/services/review/internal/mentor_cards.py", "watch", "--date", d.isoformat(), "--until", "23:50"], cwd=str(ROOT),
                                         stdout=lg, stderr=lg, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0))
            except OSError as e:
                log(f"[mentor_cards] 跳过 {e!r}")
            # 10/28 晚用户令: 你贴交割单后, 当天 md「### 复盘持仓」自动补上收盘持仓的股票名(只名字; 你写的不动; 零 token)
            run([PY, "-X", "utf8", "scripts/services/document/md/sync_holdings_md.py", "--date", d.isoformat()], "md 复盘持仓补名", 60)
            # 11/4 用户批: 交割单→机械核销报告(买卖点 vs 当日走势, 零 token)
            run([PY, "-X", "utf8", "scripts/services/trade/dfcf/reconcile_fills.py", "--date", d.isoformat()], "交割单机械核销", 120)
            # 10/28 晚用户令: 回看页(viewer)收盘后第一轮就先出; 你贴交割单后(snapshots/<日>_成交_*.txt 比页面新)下一轮自动重出、补上你的成交(零 token)
            # 11/3 用户: 统一入口 docs/private/replay_viewer.html 之前没人更新——同一轮顺带重出，且把 v2 consult 落盘也当触发条件
            try:
                vh = ROOT / "results" / "inv-stock" / "paperline" / f"viewer_{d.isoformat()}.html"
                unified = ROOT / "docs" / "private" / "replay_viewer.html"
                snaps = list((ROOT / "scripts" / "dfcf" / "snapshots").glob(f"{d.isoformat()}_成交_*.txt"))
                consult = ROOT / "results" / "_live" / d.isoformat() / "consult"
                consult_new = [p for p in consult.rglob("*") if p.is_file() and (not unified.exists() or p.stat().st_mtime > unified.stat().st_mtime)] if consult.exists() else []
                # 11/22 用户令: 生成 viewer 后 tzzb 账本又更新(常见 23:10 后)也要自动重出
                tzzb_new = (not unified.exists() or any(
                    p.stat().st_mtime > unified.stat().st_mtime
                    for p in (ROOT / "downloads" / "tzzb").glob("*/state.json")))
                need = (not vh.exists()
                        or any(f.stat().st_mtime > vh.stat().st_mtime for f in snaps)
                        or not unified.exists()
                        or bool(consult_new)
                        or tzzb_new)
                if (ROOT / "results" / "_live" / d.isoformat()).exists() and need:
                    rc_vw, _ = run([PY, "-X", "utf8", "scripts/paperline/viewer.py", "--date", d.isoformat()], "回看页 viewer", 900)
                    summary["viewer"] = "完成" if rc_vw == 0 else "失败"
                    if rc_vw == 0 and vh.exists():   # 按日版也留一份(历史排查用)
                        import shutil
                        shutil.copy2(vh, ROOT / "docs" / "private" / f"replay_viewer_{d:%Y%m%d}_live.html")
                    rc_uv, _ = run([PY, "-X", "utf8", "scripts/ontology/knowledge/replay_viewer.py", "--date", d.isoformat()], "统一回看页 replay_viewer", 900)
                    summary["replay_viewer"] = "完成" if rc_uv == 0 else "失败"
            except OSError as e:
                log(f"[viewer] 跳过 {e!r}")
        # 10/16 晚 B11: 每轮末尾给画像打快照(本轮蒸馏改了才升版本, 没改=秒退); --only persona_snap = 08:00 盘前兜底
        if (not only or "persona_snap" in only) and not a.dry:
            rc_ps, _ = run([PY, "-X", "utf8", "scripts/services/mentor/skills_ver/persona_versions.py", "snapshot", "--all", "--why", f"check-md {d.isoformat()} {dt.datetime.now():%H:%M}"], "画像快照", 600)
            summary["persona_snap"] = "完成" if rc_ps == 0 else "失败"
            # 10/21 晚(★12): 新 paper 09:00 首版前先备好当天第一份事实包(交易日 08:00 这轮), 免得 6 条链 09:00 同时等现做
            if only and "persona_snap" in only and dt.date.today().weekday() < 5:
                rc_fx, _ = run([PY, "-X", "utf8", "scripts/paperline/vendor/facts_pack.py", "--skill", "zhiyingjuexin", "--build", "--wait", "300"], "新 paper 盘前事实包", 360)
                summary["facts_pack_premarket"] = "完成" if rc_fx == 0 else "失败"
        # 10/18: 导师名片按最新账本数据给下一交易日重算(原只在次日 0915 facts 首次用到时懒生成, 已存在就不再刷新 → 当晚补进的账本数据进不去)
        if (not only or "case_log" in only) and not a.dry:   # 10/18 用户定: 停用 32B 推测层, 改由全量操作日志卡(机械, 零 token, 幂等; 全量重算约 3 秒)
            rc_cl, _ = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/case_log.py"], "导师操作日志卡", 300)
            # 10/19: 日卡解读按 100% 覆盖做 —— 原先只在 10/18 晚全量跑过一次, 之后新出的有成交日卡没人解读(覆盖率逐日下滑);
            #   每晚对在跑导师补当月(和上月, 防月初)缺的; 已解读的日期自动跳过, 一般每人 0~1 个会话
            _m0 = d.strftime("%Y-%m")
            _m1 = (d.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
            run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/case_annotate.py", "--months", f"{_m0},{_m1}"], "日卡解读增量(在跑导师, 补新出的有成交日)", 3600)
            run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/case_log.py"], "导师操作日志卡(并入新解读)", 300)
            run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/hold_mining.py"], "持仓手法挖掘(滚动验证)", 300)
            summary["case_log"] = "完成" if rc_cl == 0 else "失败"
            OLD_PAPER_ON() and run([PY, "-X", "utf8", "scripts/paperline/vendor/t_review.py", "--date", d.isoformat()], "做T 复盘(事后最优 T 标签)", 300)   # 10/18 晚
            OLD_PAPER_ON() and run([PY, "-X", "utf8", "scripts/paperline/vendor/t_knowledge.py"], "做T 知识包", 120)   # 10/18 晚: 全体 skill 做T 技巧(正反面)给决策T
            OLD_PAPER_ON() and run([PY, "-X", "utf8", "scripts/paperline/vendor/t_skill.py"], "品种 skill 数据画像(银行股/纳指)", 120)   # 10/18 晚
            # run([PY, "-X", "utf8", "scripts/paperline/vendor/t_private_report.py"], "牧原私有报告(snapshots/report_private.html)", 120)   # 10/22 晚用户令: report_private.html 删掉、代码暂留 → 每晚不再生成
            if (ROOT / "scripts" / "dfcf" / "snapshots" / "order-skill" / "eval_day.py").exists():   # 10/19: 盘中挂单建议逐档对账(私有, 不进 git)
                run([PY, "-X", "utf8", "scripts/dfcf/snapshots/order-skill/eval_day.py", "--date", d.isoformat()], "盘中挂单建议对账(私有 order-skill)", 120)
                run([PY, "-X", "utf8", "scripts/dfcf/snapshots/order-skill/real_log.py", "--date", d.isoformat()], "实盘决策日志+T+1/T+3 结算(私有, 照建议 vs 自主)", 120)   # 10/19 晚
            OLD_PAPER_ON() and run([PY, "-X", "utf8", "scripts/paperline/vendor/rand_baseline.py"], "RAND 抛硬币基准", 600)   # 10/18 晚 P0: 各链 vs 随机选股
            OLD_PAPER_ON() and run([PY, "-X", "utf8", "scripts/paperline/vendor/signal_lab.py"], "分钟级信号实验室", 1200)   # 10/18 晚 P2: MOM/REV/VWAP/TFI/RAND 滚动验证
            run(["node", "scripts/services/market/quotes/refresh_daily_cache.mjs"], "日线缓存整体补到最新(读本地行情库, 零网络; report / daily_digest / 撮合前收兜底 / 振幅中位都读它)", 900)   # 10/20 晚: 原只按需补, 1570 只里 1554 只过期
            run([PY, "-X", "utf8", "scripts/services/market/quotes/indicators_db.py", "--date", d.isoformat()], "均线/三态/风险仓位 全市场快照", 900)   # 10/18 晚 A+C: downloads/market/<日>/indicators.jsonl
            run([PY, "-X", "utf8", "scripts/services/market/internal/collect_cb_facts.py", "--date", d.isoformat()], "可转债事实表(溢价率/强赎/正股涨停/热点妖债; 土豆链次日注入)", 300)   # 10/19 用户口述转债逻辑
            run([PY, "-X", "utf8", "scripts/ontology/knowledge/theme_tree.py", "--build", "--date", d.isoformat()], "产业树(方向>大簇>子簇>成员; 当日涨停 weight 4 + md/rules.md; topology/主题面板/自选共用)", 300)   # 11/5 用户定层级
            run([PY, "-X", "utf8", "scripts/utils/lib/forecast_my.py", "--date", d.isoformat()], "「我的判断」入账+核销(issued/available/target 统一)", 120)   # 11/5 TODO 14
            run([PY, "-X", "utf8", "scripts/services/liveline/internal/signal_odds.py", "--one", d.isoformat(), "--fill"], "信号统计期望(当天, 含同池超额/分市况/排队成交率)", 1800)   # 11/5 TODO 15~17
            run([PY, "-X", "utf8", "scripts/services/liveline/internal/signal_odds.py", "--merge"], "信号统计期望合并", 180)
            run([PY, "-X", "utf8", "scripts/services/market/internal/topology.py", "--date", d.isoformat()], "市场拓扑(每只票的邻居: 扣大盘相关60/20 + 东财行业 + 申万 + F10 概念 + 期货; 只做预取参考)", 300)   # 10/19 晚 TODO 二-13
            run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/regime_trades.py"], "导师×三态 胜率/盈亏比/期望", 1200)
            OLD_PAPER_ON() and run([PY, "-X", "utf8", "scripts/paperline/vendor/settle_decisions.py", "--date", d.isoformat(), "--backfill", f"{d.isoformat()}:{d.isoformat()}", "--summary", "scripts/paperline/vendor/decisions/summary.md"], "决策日志延迟结算(T+1/T+3, 零 token; 反思按 CHAIN_REFLECTION 白名单)", 900)   # 10/19 晚
            OLD_PAPER_ON() and run([PY, "-X", "utf8", "scripts/paperline/vendor/paper_vs_real.py", "--date", d.isoformat()], "paper vs 导师真人 偏离归因(写进各 skill fingerprint, 蒸馏消费)", 300)   # 10/19   # 10/18 晚 B: 写各导师 fingerprint.md AUTO:三态 块
            run([PY, "-X", "utf8", "scripts/services/document/bilibili/up_case_log.py"], "B站 UP 日卡", 600)   # 10/18 晚: 画面 BS / 持仓 / 原话 + 行情
        if (not only or "mentor_cards" in only) and not a.dry:
            nd = _next_td(d, _bb().load_holidays()).isoformat()
            rc_mc, _ = run([PY, "-X", "utf8", "scripts/services/mentor/tzzb/mentor_cards.py", "--date", nd], f"导师名片 {nd}", 300)
            summary["mentor_cards"] = "完成" if rc_mc == 0 else "失败"
        # 11/11 用户令: A 方案兜底——每晚全量轮末尾把 skills/ 刷到 .claude/skills（snapshot/distill/case_log 钩子之外的保险）
        if not a.dry and not only:
            rc_ss, _ = run(["node", "scripts/utils/sync_skills.mjs"], "skills 同步(.claude)", 300)
            summary["skills_sync"] = "完成" if rc_ss == 0 else "失败"
        # 10/14 用户令(爬虫要主动报问题, 不能等用户发现): 每轮末尾零 token 采集健康巡检, 红/黄写进本轮摘要, 报告 scripts/engine/review/health/reports/<日>.md
        if not a.dry and not (only and only <= {"mix", "mix_learn", "persona_snap", "review07"}):
            rc_h, out_h = run([PY, "-X", "utf8", "scripts/engine/review/health/daily_health.py"], "采集健康巡检", 300)
            hj = _json_tail(out_h)
            summary["health"] = f"红 {hj.get('red', '?')} / 黄 {hj.get('yellow', '?')}(详见 {hj.get('report', 'scripts/engine/review/health/reports/')})"
            log(f"[health] → {summary['health']}")
            # 10/24 用户重定: 停更(连续 ≥20 个交易日没更新)由 revival_check 单独推; 复活写进下面的 check md 总结微信
            rc_rv, out_rv = run([PY, "-X", "utf8", "scripts/engine/review/health/revival_check.py"], "导师停更 / 复活检查", 120)
            rv = _json_tail(out_rv) if rc_rv == 0 else {}
            summary["revival"] = (f"新停更 {len(rv.get('stale_new') or [])} / 复活 {len(rv.get('revived') or [])}" if rc_rv == 0 else "失败")
            try:   # 10/24 用户: check md 总结微信(每天最后一轮 23 点后推 1 条; 复活写在这里)
                push_summary(d, summary, rv, hj)
            except Exception as e:   # noqa: BLE001
                log(f"[summary] 推送失败 {e!r}")
        # 10/17 健壮性 M14: 收尾步骤失败原先只写进 summary, 退出码仍 0 → sys_job_log 记成功, daily_health 红线看不到
        tail_failed = [k for k, v in summary.items() if isinstance(v, str) and v.startswith("失败")]
        if tail_failed:
            summary["tail_failed"] = tail_failed
        log(f"===== 本轮结束: {json.dumps(summary, ensure_ascii=False)} =====")
        print("JSON:" + json.dumps(summary, ensure_ascii=False))
        return 1 if failed else (3 if tail_failed else 0)
    finally:
        if LOG_FH:
            LOG_FH.close()
        if LOCK_F.exists() and LOCK_F.read_text().strip() == str(os.getpid()):
            LOCK_F.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
