# -*- coding: utf-8 -*-
"""kline_similar_daily.py — K 线相似度的每日数据准备（2026-11-13 建，零 token）

解决两个断点：
  ① downloads/quotes/stock/minute_path 停在 10-23 → build_kline_similar 没有历史候选；
  ② live v2 没有 live_*/paper_* must_state → build_kline_similar --pool 取不到候选。
本脚本：
  1) 从当日 premarket_focus / zixuan_plan / watch_seed / collect_pool 取代码，写 kline_similar_codes.json；
  2) 补这些代码近 N 个交易日的 1 分钟历史路径（stock_minute_path.py，幂等，已存在的跳过）；
  3) 盘后用当天 kline_minute_live 生成 10:00/10:30/11:30/14:00 四份预计算（供复盘；次日盘中由 runtime 再生成）。

用法：
  python kline_similar_daily.py --date 2026-11-12 --days 20
  python kline_similar_daily.py --date 2026-11-12 --days 3 --skip-build
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PY = str(ROOT / "scripts" / ".venv" / "Scripts" / "python.exe")
LIVE = ROOT / "results" / "_live"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _j(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def codes(day):
    d = LIVE / day
    out = set()
    pf = _j(d / "premarket_focus.json")
    for k in ("right", "left", "t1", "t0"):
        for x in pf.get(k) or []:
            if x.get("code"):
                out.add(str(x["code"]))
    zp = _j(d / "zixuan_plan.json")
    for t in zp.get("themes") or []:
        for s in t.get("stocks") or []:
            if s.get("code"):
                out.add(str(s["code"]))
    for g in zp.get("card") or []:
        for c in g.get("codes") or []:
            out.add(str(c))
    ws = _j(d / "watch_seed.json")
    for k in ("seed", "manual"):
        for x in ws.get(k) or []:
            if x.get("code"):
                out.add(str(x["code"]))
    return sorted(c for c in out if len(c) == 6 and c[:1] in "036")


def run(cmd, label, timeout):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=NOWIN)
        tail = (r.stdout or r.stderr or "").strip().splitlines()[-2:]
        print(f"[{label}] exit={r.returncode} {' / '.join(tail)}")
        return r.returncode
    except subprocess.TimeoutExpired:
        print(f"[{label}] 超时 {timeout}s")
        return 124


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--skip-build", action="store_true")
    a = ap.parse_args()
    cs = codes(a.date)
    if not cs:
        print("没有候选代码（focus/plan/seed/collect_pool 都空）；退出")
        return 1
    cfile = LIVE / a.date / "kline_similar_codes.json"
    cfile.parent.mkdir(parents=True, exist_ok=True)
    cfile.write_text(json.dumps(cs, ensure_ascii=False), encoding="utf-8")
    print(f"候选 {len(cs)} 只 → {cfile.relative_to(ROOT)}")
    rc1 = run([PY, "-X", "utf8", "scripts/services/market/internal/stock_minute_path.py",
               "--codes-file", str(cfile), "--days", str(a.days)], f"分钟路径近{a.days}日", 2400)
    rc2 = 0
    if not a.skip_build:
        for at in ("10:00", "10:30", "11:30", "14:00"):
            rc2 |= run([PY, "-X", "utf8", "scripts/tools/research/build_kline_similar.py",
                        "--date", a.date, "--pool", "--live", "--at", at, "--peers"],
                       f"K线相似 {at}", 300)
    return 0 if rc1 == 0 and rc2 == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
