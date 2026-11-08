# backfill_inference.py — 推理+回填全链编排(2026-10-07 晚定稿: 一条命令跑完整流水, 用户手动喊)
# 流水(每 UP 顺序执行, 前置依赖天然衔接):
#   ① ollama 探活/唤醒(挂了自动拉起)
#   ② (10/18 停用) B' tzzb 推测层续账 32B——改由全量操作日志卡 scripts/services/mentor/tzzb/case_log.py
#   ②' tzzb distill 核销+沉淀 [云端 token]: 每 ledger 一个 claude 会话, 按 tzzb-skill
#       workflows/distill.md 流程对未蒸馏日核销+增补 persona rules(修订记录即断点账本)
#   ③ 每 UP: 下载+ASR(14b 纠错)+VL 视觉 [本机 GPU, 零 token, --max N 个]
#   ④ 每 UP: md sum + distill 沉淀 persona [云端 claude, 花 token, 幂等——只处理新产物]
# 用法(venv python):
#   全默认(三 UP 各 10 视频 + B'):   python backfill_inference.py
#   只跑天哥+卢本圆 各 10 个:        python backfill_inference.py --ups qushitiange,lubenyuan
#   桃哥不跑/别的默认:               python backfill_inference.py --ups qushitiange,lubenyuan,taoge
#   跳过 B'(推测层不缺账时):         python backfill_inference.py --skip-b
#   tzzb 核销档位:                   --tzzb-days 3 --tzzb-ledgers liuyiqing,a658(默认五人+新5人)
#   跳过 tzzb 核销(纯视频晚):        --skip-tzzb-distill
#   只跑 GPU 段(不花 token):         python backfill_inference.py --gpu-only
#   只跑 token 段(sum+distill):      python backfill_inference.py --llm-only
#   调视频数:                        python backfill_inference.py --max 5
# token 用量估算(经验值):
#   视频侧: 每视频 ≈ 1 distill + md 摊薄 ≈ 10-25k → 10 视频/UP ≈ 15-25 万
#   tzzb 核销: 每会话(含 N 天) ≈ 20-50k → 10 ledger × 3 天 ≈ 20-50 万(建议分晚跑)
#   B' + 下载/ASR/VL = 零 token
# 停法: 建 scripts/services/document/bilibili_backfill/PAUSE(+PAUSE_llm) 或 Ctrl+C; 全程幂等可断点续跑
import argparse, subprocess, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
ENGINE = "scripts/services/document/bilibili_backfill/backfill_bilibili.py"
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import mentors  # noqa: E402  10/17 二B-4: 导师登记表
DEFAULT_UPS = ",".join(sorted(mentors.ids("UP"), key=lambda u: u == "taoge"))   # 桃哥排最后(原默认口径)
DEFAULT_TZZB = ",".join(mentors.active_ids("tzzb"))   # 10/18: 退出 paper 的导师不花 token

def ollama_up(timeout_s=60):
    def alive():
        try: urllib.request.urlopen("http://localhost:11434", timeout=3); return True
        except Exception: return False
    if alive(): print("[0] ollama 活着"); return True
    print("[0] ollama 未响应, 拉起 Ollama app...")
    subprocess.Popen(["cmd", "/c", "start", "", r"C:\Users\admin\AppData\Local\Programs\Ollama\ollama app.exe"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))   # 10/18 L12: cmd 本身不闪窗(Ollama 托盘程序照常起)
    for i in range(timeout_s // 5):
        time.sleep(5)
        if alive(): print(f"[0] ollama 就绪(第 {i+1} 试)"); return True
    print("[0] FAIL: 未就绪"); return False

def tzzb_distill(ledger, days):
    """tzzb 侧核销+沉淀(云端 token): 单 claude 会话按 tzzb-skill distill 工作流跑 ≤days 天"""
    import subprocess as sp
    prompt = (f"调用 skills/tzzb-skill 的 distill 工作流(先读 skills/tzzb-skill/workflows/distill.md), "
              f"对 ledger={ledger} 执行: 找出 md 中该 ledger 尚未核销的最近 ≤{days} 天(以 persona/rules.md "
              f"修订记录+【推测】层为断点账本), 逐日核销+增补 persona(profile/rules/language, 全带锚点, "
              f"修订记录逐条带日期). 最多 {days} 天, 完成后 stdout 末行打印 DISTILL_OK {ledger}")
    print(f"=== [tzzb-distill] {ledger} x{days}天(云端 token) ===", flush=True)
    # 10/12 §5.3: 改走公共模块 claude_call(json 信封/哨兵整行匹配/成本账本)
    sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
    from claude_call import call as claude_call, LEAN_ARGS
    r = claude_call(prompt, tag=f"tzzb-distill:{ledger}", permission="skip", timeout=1800,
                    sentinels=[f"DISTILL_OK {ledger}"], require_sentinels=True,
                    extra_args=LEAN_ARGS + ["--tools", "Read,Write,Edit,Grep,Glob,Bash"])   # 10/15 A13①
    ok = r.ok
    print(f"--- {ledger} {'OK' if ok else '未出哨兵(产物仍可能部分落地, 重跑幂等) ' + ' | '.join(r.errors)[:200]}", flush=True)

def run(label, *cmd):
    print(f"=== {label} ===", flush=True)
    r = subprocess.run([sys.executable, "-X", "utf8", *cmd], cwd=str(ROOT))
    print(f"--- {label} 退出码 {r.returncode}", flush=True)
    return r.returncode == 0

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ups", default=DEFAULT_UPS, help="逗号分隔; 桃哥不跑就删掉 taoge")
    ap.add_argument("--max", type=int, default=10, help="每 UP 本次最多处理视频数")
    ap.add_argument("--skip-b", action="store_true", help="跳过 B' tzzb 推测层")
    ap.add_argument("--gpu-only", action="store_true", help="只跑下载+ASR+VL(零 token)")
    ap.add_argument("--llm-only", action="store_true", help="只跑 md sum+distill(纯 token)")
    ap.add_argument("--skip-tzzb-distill", action="store_true", help="跳过 tzzb 核销(纯视频晚)")
    ap.add_argument("--tzzb-days", type=int, default=3, help="每 ledger 本次核销天数上限")
    ap.add_argument("--tzzb-ledgers", default=DEFAULT_TZZB,
        help="要核销的 tzzb ledger(默认=登记表全部 tzzb 导师, 一视同仁 10/7 用户令)")
    a = ap.parse_args()
    ups = [u.strip() for u in a.ups.split(",") if u.strip()]
    print(f"=== backfill_inference 开工 ups={ups} max={a.max} tzzb_days={a.tzzb_days} ===", flush=True)
    # 10/18 用户定: 停用 32B 写 tzzb 推测层(新导师 5 人在线复核: 被判空话删掉的 7%~81%, 平均约一半不能用) → 改由全量操作日志卡(scripts/services/mentor/tzzb/case_log.py, 机械零 token)
    #   B' 步骤不再跑; tzzb 核销(云端)照旧
    if not a.llm_only and not a.skip_tzzb_distill:
        for lid in [x.strip() for x in a.tzzb_ledgers.split(",") if x.strip()]:
            tzzb_distill(lid, a.tzzb_days)
    for up in ups:
        if not a.llm_only:
            run(f"[GPU] {up} 下载+ASR+VL x{a.max}(本机, 零 token)",
                ENGINE, "--up", up, "--stage", "download", "--max", str(a.max), "--desc", "--ignore-window")
        run(f"[LLM] {up} md sum + distill(云端 token, 幂等)", ENGINE, "--up", up, "--llm-batch")
    print("=== BACKFILL INFERENCE DONE ===", flush=True)
