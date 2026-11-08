# -*- coding: utf-8 -*-
"""dep_lint.py — 依赖/分层静态扫描 v0（2026-11-07；零 token，只读）

目标（TODO 11 的“先静态扫描”）：
  - 禁 import temp / legacy / paper_line / paper_v1 / paper_v2 / chain._archive；
  - 低层不许 import 高层：L0 ontology/utils/config → L1 services internal/chain common → L2 services facade/engine/paperline → L3 api/live runtime；
  - 解析不到模块的 import 单独列“unresolved”，不当违规。
输出 results/health/dep_lint.md；退出码 0（报告制，不挡构建）。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/engine/review/health/dep_lint.py
"""
import ast
import collections
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "results" / "health" / "dep_lint.md"
FORBIDDEN = ("temp", "legacy", "paper_line", "paper_v1", "paper_v2", "chain._archive")
# 共享底座/公开查询：跨域使用是设计允许的，单列不判违规（真正重构另行立项）
SHARED = {"manual_backfill", "kline_db", "open_bins", "pack", "world_snapshot"}
SKIP_PARTS = (".venv", "__pycache__", "temp", "/test/", "/tools/", "/vendor/", "/snapshots/")


def layer(rel):
    if rel.startswith("scripts/ontology/") or rel.startswith("scripts/utils/lib/") or rel.startswith("scripts/config/"):
        return 0, "L0"
    if rel.startswith("scripts/services/liveline/runtime/") or rel.startswith("scripts/api/"):
        return 3, "L3"
    if "/internal/" in rel or rel.endswith("scripts/chain/common.py"):
        return 1, "L1"
    if rel.startswith("scripts/engine/") or rel.startswith("scripts/paperline/") or rel.startswith("scripts/services/"):
        return 2, "L2"
    return 9, "?"


def main():
    files, index = [], collections.defaultdict(set)
    for p in ROOT.glob("scripts/**/*.py"):
        rel = p.relative_to(ROOT).as_posix()
        if any(x in rel for x in SKIP_PARTS):
            continue
        files.append((rel, p))
        parts = rel[:-3].split("/")[1:]
        for i in range(1, len(parts) + 1):
            index[".".join(parts[-i:])].add(rel)
    unresolved, bad, edges = [], [], collections.Counter()
    for rel, p in files:
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        src_layer, src_name = layer(rel)
        # 只看模块级 import；函数内惰性 import 不当加载期越层
        for n in tree.body:
            names = []
            if isinstance(n, ast.Import):
                names = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                names = [n.module] + [f"{n.module}.{a.name}" for a in n.names]
            for name in names:
                low = name.lower()
                if any(low == f or low.startswith(f + ".") for f in FORBIDDEN):
                    bad.append((rel, name, "forbidden"))
                    continue
                if name.split(".")[-1] in SHARED:
                    continue
                hits = index.get(name) or index.get(name.split(".")[-1]) or set()
                if len(hits) != 1:
                    if not hits:
                        unresolved.append((rel, name))
                    continue
                target = next(iter(hits))
                if target == rel:
                    continue
                tgt_layer, tgt_name = layer(target)
                edges[(src_name, tgt_name)] += 1
                if src_layer != 9 and tgt_layer != 9 and tgt_layer > src_layer:
                    bad.append((rel, name, f"{src_name}->{tgt_name} ({target})"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    L = ["# 依赖/分层静态扫描 v0（2026-11-07）", "",
         f"> 扫描 {len(files)} 个活跃 Python 文件；违规 {len(bad)}；unresolved {len(unresolved)}。",
         "> v0 启发式：模块名唯一匹配才判层，模糊/多匹配跳过；不挡构建。", "",
         "## 已判层 import 边", ""]
    L += [f"- {a} → {b}: {n}" for (a, b), n in edges.most_common(30)]
    L += ["", "## 违规", ""]
    L += [f"- `{f}` import `{m}`：{why}" for f, m, why in bad[:80]] or ["- 无"]
    L += ["", "## unresolved（前 40，仅提示）", ""]
    L += [f"- `{f}` → `{m}`" for f, m in unresolved[:40]] or ["- 无"]
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"files={len(files)} bad={len(bad)} unresolved={len(unresolved)} → {OUT}")
    for f, m, why in bad[:20]:
        print("BAD", f, m, why)


if __name__ == "__main__":
    main()
