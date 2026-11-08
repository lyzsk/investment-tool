# -*- coding: utf-8 -*-
"""redistill_asof.py — 用新 as-of 情境卡重蒸馏（11/7 用户批；花 token，先备份再改）

范围：默认 3 位 tzzb 导师（zhiyingjuexin/liuyiqing/buchitudou0），从 samples.jsonl 里
      最早有 full 卡的那天到指定 --to；桃哥另走 UP 分支（当前 11/02~11/06 没有 frame_bs 卡，跳过）。
做法：逐日、逐人增量蒸馏；以 results/redistill/asof_cards/<D>/cards.md 为主证据，
      downloads/distill_pack/<D>/ 的 md 事实只做交叉核对；outcome 只给核销，不当情境。
安全：运行前把 persona 整目录快照到 results/redistill/before/<D>/<ledger>/；
      每天跑完复制到 after/ 并生成 diffs/<D>.md；失败即停，不继续污染。
用法：
  ... redistill_asof.py --from 2026-10-26 --to 2026-11-06            # dry-run 列表
  ... redistill_asof.py --from 2026-10-26 --to 2026-11-06 --execute  # 真跑（花 token）
  ... redistill_asof.py --days 2026-10-26 --execute                  # 单日试点
"""
import argparse
import datetime as dt
import difflib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "services" / "mentor" / "tzzb"))
import claude_call as CC  # noqa: E402
import asof_cards as AC  # noqa: E402

DEFAULT_LEDGERS = "zhiyingjuexin,liuyiqing,buchitudou0"
OUT = ROOT / "results" / "redistill"
PERSONA_FILES = ("rules.md", "profile.md", "cases.md", "rule_log.md", "rules_index.md",
                 "profile_index.md", "rule_triggers.json", "cases_auto.jsonl", "fills_rt.jsonl")


def sample_days(ledgers, start, end):
    days = set()
    for ledger in ledgers:
        f = AC.samples_file(ledger)
        if not f.exists():
            continue
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            d = str(r.get("date") or "")
            s = r.get("situation") or {}
            q = s.get("quality") if isinstance(s, dict) else None
            if d and start <= d <= end and q in ("full", "minute_panel", "minute_only"):
                days.add(d)
    return sorted(days)


def snapshot(day, ledgers):
    """只在第一次跑时留基线；重跑不覆盖，避免把已改过的状态当 before。"""
    base = OUT / "before" / day
    for ledger in ledgers:
        src = ROOT / "skills" / f"{ledger}-skill" / "persona"
        dst = base / ledger
        if dst.exists():
            continue
        if src.exists():
            shutil.copytree(src, dst)


def after_and_diff(day, ledgers):
    base = OUT / "after" / day
    diffs = [f"# {day} 重蒸馏前后 diff", ""]
    for ledger in ledgers:
        src = ROOT / "skills" / f"{ledger}-skill" / "persona"
        dst = base / ledger
        if dst.exists():
            shutil.rmtree(dst)
        if src.exists():
            shutil.copytree(src, dst)
        diffs.append(f"## {ledger}")
        for name in PERSONA_FILES:
            a, b = OUT / "before" / day / ledger / name, dst / name
            if not a.exists() and not b.exists():
                continue
            ta = a.read_text(encoding="utf-8", errors="replace").splitlines() if a.exists() else []
            tb = b.read_text(encoding="utf-8", errors="replace").splitlines() if b.exists() else []
            if ta == tb:
                diffs.append(f"- {name}: 无变化")
                continue
            d = list(difflib.unified_diff(ta, tb, fromfile=f"before/{ledger}/{name}", tofile=f"after/{ledger}/{name}", lineterm=""))
            diffs.append(f"- {name}: +{sum(1 for x in d if x.startswith('+') and not x.startswith('+++'))} / -{sum(1 for x in d if x.startswith('-') and not x.startswith('---'))}")
            diffs.extend(["```diff", *d[:400], "```"])
        diffs.append("")
    (OUT / "diffs").mkdir(parents=True, exist_ok=True)
    (OUT / "diffs" / f"{day}.md").write_text("\n".join(diffs), encoding="utf-8")


def prompt_for(day, ledgers, cards_md, tight=True):
    extra = ("\n本次为控成本：**只做核销/补证据，不新增规则、不改机械触发、不跑 rule_exam、不刷新索引**（驱动器具零 token 刷新）；"
             "每人最多改 rules.md/profile.md/rule_log.md 各一处；禁止整文件读；最终每人只写 1~3 行改动清单。\n") if tight else ""
    return f"""调用 skills/tzzb-skill/workflows/distill.md 的 LLM 提取流程，对以下 {len(ledgers)} 个 ledger 逐一执行 {day} 的 **as-of 重蒸馏**：

{', '.join(ledgers)}

本次是“新架构重蒸馏对照”，该日已有按 md 的蒸馏结果；不要再整段重写，只做增量核销/修正/新增，diff 尽量小。

主证据：`{cards_md}`（每张卡的 situation 是 first_t 当时可见；outcome 单独放，**outcome 只给核销，不得当情境引用**）。
辅助：`downloads/distill_pack/{day}/_common.md` 与 `downloads/distill_pack/{day}/<ledger>.md`（md 事实只做交叉核对）。
{extra}
硬约束：
- quality=full 才能支撑盘中规则；minute_panel/minute_only 只能支撑分钟级观察并显式标注；daily_only 只做日线级，不得冒充盘中情境。
- 每条规则必须带个股+日期+情境五维+证据链；只有 n 没有个股/情境=不得沉淀。
- 不改已有规则的出生日；新旧冲突按 workflow 的“旧规则保留历史状态、新做法另起一条”处理。
- 只改 `skills/<ledger>-skill/persona/` 下的文件，不改别的 skill。
- 每完成一个 ledger，stdout 打印一行 `DISTILL_OK {day} <ledger>`；全部完成后最后一行 `ALL_DISTILL_DONE`。
最终回复开头重新列出全部 DISTILL_OK 行，再写改动清单（每人几行），最后一行 ALL_DISTILL_DONE。"""


def refresh_indexes(ledgers):
    """模型不跑索引，驱动器零 token 刷新；失败只告警。"""
    for ledger in ledgers:
        try:
            subprocess.run(["node", str(ROOT / "scripts" / "services" / "document" / "md" / "gen_rules_index.mjs"),
                            "--skill", ledger], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
            subprocess.run([sys.executable, "-X", "utf8",
                            str(ROOT / "scripts" / "services" / "document" / "md" / "gen_profile_index.py"),
                            "--skill", ledger, "--no-llm"], cwd=str(ROOT), capture_output=True, text=True, timeout=300)
        except Exception as e:   # noqa: BLE001
            print(f"[{ledger}] 索引刷新失败: {e}", flush=True)


def snapshot_versions(day, ledgers):
    """每次重蒸馏后落 skill 版本（旧/改/删都进 skills_versions；零 token）。"""
    for ledger in ledgers:
        try:
            r = subprocess.run([sys.executable, "-X", "utf8",
                                str(ROOT / "scripts" / "services" / "mentor" / "skills_ver" / "persona_versions.py"),
                                "snapshot", "--skill", ledger, "--why", f"as-of 重蒸馏 {day}"],
                               cwd=str(ROOT), capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                print(f"[{ledger}] 版本快照失败: {(r.stderr or r.stdout)[-200:]}", flush=True)
        except Exception as e:   # noqa: BLE001
            print(f"[{ledger}] 版本快照异常: {e}", flush=True)


def run_day(day, ledgers, max_usd_remain):
    cards_dir = OUT / "asof_cards" / day
    cards_dir.mkdir(parents=True, exist_ok=True)
    buckets = AC.build(day, ledgers)
    (cards_dir / "cards.json").write_text(json.dumps(buckets, ensure_ascii=False, indent=1), encoding="utf-8")
    (cards_dir / "cards.md").write_text(AC.to_md(day, buckets), encoding="utf-8")
    snapshot(day, ledgers)
    r = CC.call(prompt_for(day, ledgers, cards_dir / "cards.md"), tag=f"tzzb-redistill-asof-{day}",
                permission="skip", timeout=3600, sentinels=["ALL_DISTILL_DONE"], require_sentinels=True,
                extra_args=CC.LEAN_ARGS + ["--tools", "Read,Write,Edit,Grep,Glob"])
    refresh_indexes(ledgers)
    snapshot_versions(day, ledgers)
    after_and_diff(day, ledgers)
    ok = bool(r.ok)
    print(f"[{day}] ok={ok} cost=${r.cost_usd:.3f} duration={r.duration_s/60:.1f}min errors={r.errors[:2]}", flush=True)
    print((r.result or "")[-2000:], flush=True)
    if ok:
        (OUT / "done").mkdir(parents=True, exist_ok=True)
        (OUT / "done" / f"{day}.json").write_text(json.dumps({"day": day, "cost_usd": r.cost_usd, "ledgers": ledgers}, ensure_ascii=False), encoding="utf-8")
    return ok, r.cost_usd


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-10-26")
    ap.add_argument("--to", default="2026-11-06")
    ap.add_argument("--days", default="", help="逗号分隔，指定单日/多日，覆盖 --from/--to")
    ap.add_argument("--ledgers", default=DEFAULT_LEDGERS)
    ap.add_argument("--execute", action="store_true", help="真跑；不加=只打印计划")
    ap.add_argument("--max-usd", type=float, default=30.0, help="累计花费上限，超过即停")
    a = ap.parse_args()
    ledgers = [x.strip() for x in a.ledgers.split(",") if x.strip()]
    days = [x.strip() for x in a.days.split(",") if x.strip()] if a.days else sample_days(ledgers, a.start, a.to)
    print(f"ledgers={ledgers} days={len(days)}: {days}", flush=True)
    total = 0.0
    for day in days:
        if (OUT / "done" / f"{day}.json").exists():
            print(f"[{day}] 已完成，跳过（删 done/{day}.json 可重跑）", flush=True)
            continue
        b = AC.build(day, ledgers)
        n = sum(len(v.get("cards") or []) for v in b.values())
        print(f"[{day}] 盘中卡 {n} 张；dry-run 不调模型。加 --execute 真跑。" if not a.execute else f"[{day}] 开始重蒸馏（盘中卡 {n} 张）", flush=True)
        if not a.execute:
            continue
        if total >= a.max_usd:
            print(f"累计 ${total:.2f} 已达上限 ${a.max_usd}，停止", flush=True)
            break
        ok, cost = run_day(day, ledgers, a.max_usd - total)
        total += cost
        if not ok:
            print(f"[{day}] 失败，停止后续，避免污染。", flush=True)
            break
    print(f"总花费 ${total:.3f}", flush=True)


if __name__ == "__main__":
    main()
