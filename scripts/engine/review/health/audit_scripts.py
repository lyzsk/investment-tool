# -*- coding: utf-8 -*-
"""audit_scripts.py — 脚本分层盘点（11/7 架构重构第一步；零 token，只读）

扫描 scripts/ 下活跃 py/mjs（排除 venv/temp/__pycache__/_archive），输出：
  results/health/script_inventory.csv   每个脚本一行：域/语言/层猜测/入口/重库/是否被 Java 调用
  results/health/script_inventory.md    汇总：各层数量、遗留域、Java 集成面
层猜测只是 v0 启发式，最终以 docs/research/architecture/ARCHITECTURE.md 的“一问四连”人工确认为准。
用法: python scripts/engine/review/health/audit_scripts.py
"""
import collections
import csv
import datetime as dt
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "results" / "health"
HEAVY = re.compile(r"^\s*(import|from)\s+(pandas|numpy|matplotlib|scipy|sklearn|torch|cv2|transformers|"
                   r"whisper|faster_whisper|ollama|PIL|pyarrow|soundfile|librosa|onnxruntime|akshare|"
                   r"baostock|pypinyin|mysql|pymysql)\b", re.M)
LEGACY_MARKERS = ("/_archive/", "/tools/oneoff_", "/paper_v1/", "/paper_v2/", "/dfcf/paper/")
FETCH_PREFIXES = ("scripts/services/document/bilibili", "scripts/services/document/bilibili_backfill",
                  "scripts/services/document/cls", "scripts/services/document/wechat",
                  "scripts/services/market/", "scripts/services/mentor/tzzb", "scripts/services/lhb/",
                  "scripts/services/trade/dfcf", "scripts/utils/hermes/")
ENTRY_NAMES = {"check_md_daily.py", "nightly_recalc.py", "runtime.py", "premarket_focus.py", "signals.py",
               "mentor_consult.py", "planned_dialogues.py", "theme_board.py", "watch_seed.py",
               "build_context.py", "replay_viewer.py", "live_watch.mjs", "collect_book.py",
               "market_scan.mjs", "rotation.mjs", "regime_state.py"}
TOP_DOMAINS = {"api", "chain", "config", "dfcf", "engine", "ontology", "paperline", "services", "test",
               "tools", "utils", "models"}


def domain_of(rel):
    """11/7 迁移后 domain 不再只是 scripts/<x>；services 下取二级域。"""
    parts = rel.split("/")
    if len(parts) > 2 and parts[1] == "services":
        return "services/" + parts[2] if "." not in parts[2] else "services"
    if len(parts) > 1 and parts[1] in TOP_DOMAINS:
        return parts[1]
    return "root"


def java_refs():
    pat = re.compile(r"scripts[/\\]([A-Za-z0-9_./\\-]+\.(?:py|mjs))")
    refs = set()
    for f in (ROOT.glob("inv-*/src/main/java/**/*.java")):
        try:
            refs |= {m.replace("\\", "/") for m in pat.findall(f.read_text(encoding="utf-8", errors="replace"))}
        except OSError:
            pass
    return refs


def main():
    jrefs = java_refs()
    rows = []
    for f in sorted(list(ROOT.glob("scripts/**/*.py")) + list(ROOT.glob("scripts/**/*.mjs"))):
        rel = f.relative_to(ROOT).as_posix()
        if any(x in rel for x in ("/.venv/", "/venv/", "/site-packages/", "/temp/", "__pycache__", "/_archive/", "/models/")):
            continue
        parts = rel.split("/")
        domain = domain_of(rel)
        runtime = "py" if f.suffix == ".py" else "mjs"
        text = f.read_text(encoding="utf-8", errors="replace")
        heavy = bool(HEAVY.search(text)) if runtime == "py" else False
        entry = ("__main__" in text) if runtime == "py" else True
        jcall = rel[len("scripts/"):] in jrefs
        if any(x in rel for x in LEGACY_MARKERS):
            layer = "legacy"
        elif jcall or f.name in ENTRY_NAMES:
            layer = "entry"
        elif heavy or any(rel.startswith(p) for p in FETCH_PREFIXES) or domain in ("services/kline", "models"):
            layer = "worker"
        elif domain in ("utils", "config", "ontology", "engine", "api"):
            layer = "infra"
        elif domain == "paperline":
            layer = "vendor"
        else:
            layer = "service"
        rows.append({
            "path": rel, "domain": domain, "runtime": runtime, "layer": layer,
            "entry": int(entry), "heavy": int(heavy), "java_called": int(jcall),
            "kb": round(f.stat().st_size / 1024, 1),
            "mtime": dt.datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d"),
        })
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "script_inventory.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    by_layer = collections.Counter(r["layer"] for r in rows)
    by_domain = collections.Counter(r["domain"] for r in rows)
    by_rt = collections.Counter(r["runtime"] for r in rows)
    jc = [r["path"] for r in rows if r["java_called"]]
    L = ["# 脚本分层盘点（自动生成，v0 启发式）", "",
         f"> 生成 {dt.datetime.now():%Y-%m-%d %H:%M}；共 {len(rows)} 个活跃脚本；"
         f"明细 `results/health/script_inventory.csv`。层/语言最终按 `docs/research/architecture/ARCHITECTURE.md` 人工确认。", "",
         "## 按层", "", "| 层 | 数量 |", "|---|---:|"]
    L += [f"| {k} | {v} |" for k, v in by_layer.most_common()]
    L += ["", "## 按语言", "", "| 语言 | 数量 |", "|---|---:|"]
    L += [f"| {k} | {v} |" for k, v in by_rt.most_common()]
    L += ["", "## 按域", "", "| 域 | 数量 |", "|---|---:|"]
    L += [f"| {k} | {v} |" for k, v in by_domain.most_common()]
    L += ["", f"## Java 集成面（{len(jc)} 个）", ""] + [f"- `{x}`" for x in jc]
    (OUT / "script_inventory.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"→ {OUT / 'script_inventory.md'}（{len(rows)} 个脚本；层 {dict(by_layer)}；Java 调用 {len(jc)} 个）")


if __name__ == "__main__":
    main()
