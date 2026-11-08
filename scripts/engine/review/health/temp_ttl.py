# -*- coding: utf-8 -*-
"""temp_ttl.py — 临时目录 TTL 清理（11/7 用户批；零 token，默认 dry-run）

范围：
  - `scripts/temp/`：日志/输出 *.log/.out/.err/.txt/.json/.csv/.tmp 超过 --log-days 天（默认 7）；备份超 --backup-days 天（默认 30）
  - `results/_live/<D>/`：只清 `collect_pool.json` / `picker_changes.jsonl`，按日期目录名，超过 --live-days 天（默认 30）
不碰：目录、*.py/*.ps1/*.vbs/*.sh、PAUSE、*.lock、隐私区 snapshots、downloads、results 其他文件、config。
用法:
  python scripts/engine/review/health/temp_ttl.py            # 只列，不删
  python scripts/engine/review/health/temp_ttl.py --apply    # 真删
"""
import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TEMP = ROOT / "scripts" / "temp"
LIVE = ROOT / "results" / "_live"
LIVE_FILES = ("collect_pool.json", "picker_changes.jsonl")   # 11/8: 采集池 / 盯盘池落盘, 只清这两个
LOG_SUFFIX = {".log", ".out", ".err", ".txt", ".json", ".csv", ".tmp"}
KEEP_NAMES = {"PAUSE"}
KEEP_SUFFIX = {".py", ".ps1", ".vbs", ".sh", ".lock", ".bat", ".cmd"}


def old_live(days, now=None):
    """results/_live/<D>/ 只清 LIVE_FILES；按目录名日期判定"""
    now = now or dt.datetime.now()
    cutoff = now.date() - dt.timedelta(days=days)
    out = []
    if not LIVE.exists():
        return out
    for d in LIVE.iterdir():
        if not d.is_dir():
            continue
        try:
            dd = dt.date.fromisoformat(d.name)
        except ValueError:
            continue
        if dd >= cutoff:
            continue
        for name in LIVE_FILES:
            p = d / name
            if p.is_file():
                try:
                    out.append((p, dt.datetime.fromtimestamp(p.stat().st_mtime)))
                except OSError:
                    continue
    return out


def old_files(days, suffixes=None, backup=False, now=None):
    now = now or dt.datetime.now()
    cutoff = now - dt.timedelta(days=days)
    out = []
    if not TEMP.exists():
        return out
    for p in sorted(TEMP.rglob("*")):
        if not p.is_file() or p.name in KEEP_NAMES:
            continue
        if p.suffix.lower() in KEEP_SUFFIX:
            continue
        if backup:
            low = p.name.lower()
            if not any(x in low for x in (".bak", "backup", ".old")):
                continue
        elif suffixes and p.suffix.lower() not in suffixes:
            continue
        try:
            m = dt.datetime.fromtimestamp(p.stat().st_mtime)
        except OSError:
            continue
        if m < cutoff:
            out.append((p, m))
    return out


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真删；不加=只列")
    ap.add_argument("--log-days", type=int, default=7)
    ap.add_argument("--backup-days", type=int, default=30)
    ap.add_argument("--live-days", type=int, default=30, help="results/_live 的 collect_pool/picker_changes 保留天数")
    a = ap.parse_args()
    logs = old_files(a.log_days, LOG_SUFFIX)
    backups = old_files(a.backup_days, backup=True)
    # 备份里符合日志后缀的也可能被第一组选中，去重
    seen = {str(p) for p, _ in logs}
    backups = [(p, m) for p, m in backups if str(p) not in seen]
    live = old_live(a.live_days)
    total = sum(p.stat().st_size for p, _ in logs + backups + live)
    print(f"temp TTL: logs>{a.log_days}d {len(logs)} 个 / backups>{a.backup_days}d {len(backups)} 个 / "
          f"live>{a.live_days}d {len(live)} 个 / 共 {total/1024/1024:.1f} MB")
    for p, m in (logs + backups + live)[:80]:
        print(f"  {m:%Y-%m-%d %H:%M} {p.relative_to(ROOT)} {p.stat().st_size/1024:.0f}KB")
    if len(logs + backups + live) > 80:
        print(f"  ... 其余 {len(logs + backups + live) - 80} 个")
    if a.apply:
        n = 0
        for p, _ in logs + backups + live:
            try:
                p.unlink()
                n += 1
            except OSError as e:
                print(f"  删失败 {p}: {e}")
        print(f"已删 {n} 个")
    else:
        print("dry-run：加 --apply 才删")


if __name__ == "__main__":
    main()
