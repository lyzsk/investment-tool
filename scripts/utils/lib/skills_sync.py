# -*- coding: utf-8 -*-
"""skills_sync.py — 沉淀写完 skills/ 后刷新 .claude/skills（2026-11-11 用户令）。

零 token；只调用 scripts/utils/sync_skills.mjs。失败只告警、返回 False，不阻断沉淀主流程。
用法：from skills_sync import sync as sync_skills; sync_skills("distill_daily")
"""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def sync(reason=""):
    try:
        r = subprocess.run(
            ["node", str(ROOT / "scripts" / "utils" / "sync_skills.mjs")],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=300, creationflags=NOWIN,
        )
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        ok = r.returncode == 0
        tail = out.splitlines()[-1] if out else ""
        print(f"SYNC_SKILLS {'OK' if ok else 'FAIL rc=' + str(r.returncode)}"
              + (f" | {tail}" if tail else "") + (f" | {reason}" if reason else ""), flush=True)
        return ok
    except Exception as e:  # noqa: BLE001
        print(f"SYNC_SKILLS FAIL {e!r} | {reason}", flush=True)
        return False


if __name__ == "__main__":
    raise SystemExit(0 if sync("manual") else 1)
