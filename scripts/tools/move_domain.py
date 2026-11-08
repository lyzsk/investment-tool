# -*- coding: utf-8 -*-
"""move_domain.py — 把一个 scripts/<old> 域搬到新路径，并修 parents/路径引用（11/7）

用法: python scripts/tools/move_domain.py <old_rel> <new_rel> [--dry]
例:   python scripts/tools/move_domain.py scripts/services/liveline/internal scripts/services/liveline/internal

只改代码/架构文档，不碰 skills/md/downloads/results 语料；搬完必须跑 py_compile + entrypoint。
"""
import argparse
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_FIRST = {"skills", "skills_versions", "md", "downloads", "results", "venv", "models"}
EXTS = {".py", ".mjs", ".java", ".md", ".json", ".yaml", ".yml", ".vbs", ".ps1"}


def allowed(p: Path):
    rel = p.relative_to(ROOT).as_posix()
    first = rel.split("/")[0]
    if first in SKIP_FIRST:
        return False
    if rel.startswith("scripts/temp/") or rel.startswith("scripts/legacy/"):
        return False
    if "/__pycache__/" in rel or rel.startswith("scripts/.venv/"):
        return False
    return True


def move(old_rel, new_rel, dry=False):
    old, new = ROOT / old_rel, ROOT / new_rel
    if not old.exists() and new.exists():
        print(f"已在新路径: {new_rel}")
    else:
        assert old.exists(), f"旧路径不存在: {old}"
        if not dry:
            new.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old), str(new))
        print(f"{'[dry] ' if dry else ''}move {old_rel} -> {new_rel}")
    delta = len(Path(new_rel).parts) - len(Path(old_rel).parts)
    if not dry and new.exists():
        for p in new.rglob("*.py"):
            t = p.read_text(encoding="utf-8")
            o = t
            t = re.sub(r"\.parents\[(\d+)\]", lambda m: f".parents[{int(m.group(1)) + delta}]" if int(m.group(1)) >= 1 else m.group(0), t)
            if t != o:
                p.write_text(t, encoding="utf-8")
    old_parts, new_parts = Path(old_rel).parts, Path(new_rel).parts
    old_s, new_s = "/".join(old_parts), "/".join(new_parts)
    repls = [
        (old_s, new_s), (old_s.replace("/", "\\\\"), new_s.replace("/", "\\\\")),
        ('"scripts" / ' + ' / '.join(f'"{x}"' for x in old_parts[1:]), '"scripts" / ' + ' / '.join(f'"{x}"' for x in new_parts[1:])),
        ('"scripts", ' + ", ".join(f'"{x}"' for x in old_parts[1:]), '"scripts", ' + ", ".join(f'"{x}"' for x in new_parts[1:])),
    ]
    n = 0
    if not dry:
        for p in ROOT.rglob("*"):
            if not p.is_file() or p.suffix not in EXTS or not allowed(p):
                continue
            try:
                t = p.read_text(encoding="utf-8")
            except Exception:
                continue
            o = t
            for a, b in repls:
                t = t.replace(a, b)
            if t != o:
                p.write_text(t, encoding="utf-8")
                n += 1
    print(f"{'[dry] ' if dry else ''}files updated {n}; parent delta {delta}; old={old_s} new={new_s}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    move(a.old, a.new, a.dry)
