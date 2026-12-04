# -*- coding: utf-8 -*-
"""kline_learn.py — check_md 的 K 线 LLM 学习步骤（跟随 check_md 定时轮次，不新建夜间任务）

做什么：读 results/kline/<YYYY.MM.DD>/_status.json 里已收件、但还没有 learned_at 的图，
        按 case（同票同日）分组，把日K/分时/五日一起交给全局 claude_call 路由读图，
        写一段 markdown 到 skills/market-skill/persona/kline_cases.md，并回写 learned_at。
        只写案例，不改买卖规则；单轮 ≤20 张、失败不阻断；同一 case 失败最多重试 2 次。

用法：
  python kline_learn.py --date 2026-11-20 [--dry] [--max-images 20] [--max-cases 8] [--force]
被谁调：check_md_daily.py 在 kline_inbox --all 之后（同一轮、同一把 check_md 锁）。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "utils" / "lib")]
from claude_call import call, LEAN_ARGS  # noqa: E402

CASES = ROOT / "skills" / "market-skill" / "persona" / "kline_cases.md"
MAX_IMAGES = 20
MAX_CASES = 8
MAX_COST = 3.0
MAX_ATTEMPTS = 2


def dot_date(d):
    return d.replace("-", ".")


def status_path(d):
    return ROOT / "results" / "kline" / dot_date(d) / "_status.json"


def image_path(d, name):
    base = ROOT / "downloads" / "kline" / dot_date(d)
    direct = base / name
    if direct.exists():
        return direct
    for p in base.rglob(name) if base.exists() else []:
        if p.is_file():
            return p
    return None


def load_status(d):
    p = status_path(d)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_status(d, st):
    p = status_path(d)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def clean_block(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:markdown|md)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def build_prompt(d, case, items):
    ocr = items[0][1].get("ocr") or {}
    name = ocr.get("name") or case
    code = ocr.get("code") or ""
    lines = [
        "你是A股K线复盘员。只读下面这些图片，不要修改任何文件，不要给买卖建议。",
        f"日期：{d}；标的：{name}（{code}）；同一票同日的图放在一起看。",
        "图片：",
    ]
    for img, g in items:
        lines.append(f"- {g.get('类型') or '图'}: {img}")
    lines += [
        "",
        "请只输出一段 markdown，格式严格如下（不要代码围栏）：",
        f"### {d} {name}（{code}） LLM读图沉淀 · {dt.date.today().isoformat()}",
        "- 图面事实：日K/分时/五日各自可见的趋势、量能、关键价位、板型；没有的写“无”。",
        "- 可沉淀读法：只写可复用的观察点/失效条件；不要写建议买入/卖出。",
        "- 不自信点：缺哪张图、哪个价位/时间看不清。",
        "要求 180~320 字；事实和推断分开；不要重复 OCR 文字；没有把握就写“不确定”。",
    ]
    return "\n".join(lines)


def learn_case(d, case, items, dry=False):
    imgs = [(image_path(d, n), g) for n, g in items]
    missing = [str(p) for p, _ in imgs if p is None]
    if missing:
        return False, f"图片缺失: {missing[:3]}", 0.0
    if dry:
        return True, "DRY", 0.0
    prompt = build_prompt(d, case, [(str(p), g) for p, g in imgs])
    r = call(
        prompt,
        tag=f"kline-learn-{d}-{case}",
        extra_args=LEAN_ARGS,
        allowed_tools=["Read"],
        permission="acceptEdits",
        timeout=900,
        expect_files=[],
        log_cost=True,
    )
    if not r.ok or not (r.result or "").strip():
        return False, f"llm失败 {r.errors or r.subtype or 'empty'}", r.cost_usd
    block = clean_block(r.result)
    if "### " not in block:
        return False, f"输出不是markdown案例: {block[:120]}", r.cost_usd
    CASES.parent.mkdir(parents=True, exist_ok=True)
    with CASES.open("a", encoding="utf-8") as f:
        f.write("\n\n" + block + "\n")
    return True, f"{len(block)}字", r.cost_usd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--max-images", type=int, default=MAX_IMAGES)
    ap.add_argument("--max-cases", type=int, default=MAX_CASES)
    ap.add_argument("--max-cost", type=float, default=MAX_COST)
    ap.add_argument("--force", action="store_true", help="忽略 learned_at/attempts，只用于人工重试")
    a = ap.parse_args()

    st = load_status(a.date)
    if not st:
        print(f"kline_learn {a.date}: 无 _status.json，跳过")
        return 0
    groups = defaultdict(list)
    for name, g in (st.get("images") or {}).items():
        if not g.get("收件"):
            continue
        if not a.force and (g.get("learned_at") or int(g.get("learn_attempts") or 0) >= MAX_ATTEMPTS):
            continue
        case = g.get("case") or f"{(g.get('ocr') or {}).get('code') or name}"
        groups[case].append((name, g))

    if not groups:
        print(f"kline_learn {a.date}: 无新增未读图")
        return 0

    done = fail = 0
    used_img = used_case = 0
    cost = 0.0
    for case in sorted(groups):
        items = groups[case]
        if cost >= a.max_cost:
            break
        if used_case >= a.max_cases or used_img + len(items) > a.max_images:
            continue
        ok, msg, c = learn_case(a.date, case, items, a.dry)
        cost += c or 0.0
        used_case += 1
        used_img += len(items)
        now = dt.datetime.now().isoformat(timespec="seconds")
        for name, g in items:
            if ok:
                g["learned_at"] = now
                g["learn_model"] = "global_claude_call"
                g["learn_err"] = ""
            else:
                g["learn_attempts"] = int(g.get("learn_attempts") or 0) + 1
                g["learn_err"] = msg[:300]
                g["learn_attempt_at"] = now
        if not a.dry:
            save_status(a.date, st)
        done += int(ok)
        fail += int(not ok)
        print(f"kline_learn {a.date} {case}: {'OK' if ok else 'FAIL'} {msg}")
    print(f"kline_learn {a.date}: cases={done} fail={fail} images={used_img} cost=${cost:.2f}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
