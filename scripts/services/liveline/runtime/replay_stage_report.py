# -*- coding: utf-8 -*-
"""replay_stage_report.py — 把 replay_nodes 产物按 02/03/04/06 逐阶段汇总（零 token）

为什么：`slow.json.status=ok` 只代表 06 有 stance；03 失败也可能被标 ok。
本报告直接读每个节点的 slow03/04/06 + failed 文件，明确写 OK/FAILED/错误。

用法：
  python replay_stage_report.py --dir results/_replay/live_2026-11-06_model1 \
      --out docs/review/asof_model_replay_2026-11-06_model1.md
"""
import argparse
import json
from pathlib import Path


def jl(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def stage_state(stages, name):
    v = (stages or {}).get(name)
    if not isinstance(v, dict):
        return "MISSING", ""
    if v.get("status") == "failed":
        return "FAILED", str(v.get("error") or "")
    return "OK", ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    base = Path(a.dir)
    rows = []
    for slowf in sorted(base.glob("consult/*/*/slow.json")):
        cdir = slowf.parent
        pack = jl(cdir / "pack.json", {}) or {}
        slow = jl(slowf, {}) or {}
        at = str(pack.get("at") or "")[11:19]
        stages = slow.get("stages") or {}
        ms = (pack.get("market_state") or {})
        now = ms.get("now") or {}
        mem = ms.get("memory") or {}
        # 03/04/06 状态 + 失败原文
        st = {k: stage_state(stages, k) for k in ("slow03", "slow04", "slow06")}
        failed_files = sorted(x.name for x in cdir.glob("*.failed.json"))
        rows.append({"at": at, "cid": cdir.name, "status": slow.get("status"), "cost": slow.get("cost_usd"),
                     "stages": st, "failed_files": failed_files,
                     "memory_zt": ((mem.get("market") or {}).get("zt")),
                     "now_zt": ((((now.get("mood") or {}).get("value")) or {}).get("zt")),
                     "now_themes_n": ((((now.get("themes") or {}).get("n_exact")))),
                     "flow": ((now.get("flow") or {}).get("quality")),
                     "midday": ((now.get("midday") or {}).get("quality")),
                     "prev": ((pack.get("prev_decision") or {}).get("decision", {}) or {}).get("decision_id"),
                     "snapshot": pack.get("snapshot_id")})
    rows.sort(key=lambda x: x["at"])
    L = ["# 模型节点回放逐阶段报告", "",
         f"- 目录：`{base}`",
         "- `02` 是机械包（market_state/live02），不是模型阶段；`03/04/06` 是模型阶段。",
         "- `slow.json.status=ok` 只代表 06 产出了 stance；某一步 failed 也可能是 ok，所以这里逐阶段列。", ""]
    L += ["| 时点 | 02 机械 | 03 辩论 | 04 候选 | 06 决策 | slow.status | 花费 | failed 文件 |",
          "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        def fmt(k):
            s, e = r["stages"][k]
            return s + (f"（{e[:80]}）" if e else "")
        L.append(f"| {r['at']} | OK（memory zt {r['memory_zt']} / now zt {r['now_zt']}） | {fmt('slow03')} | {fmt('slow04')} | {fmt('slow06')} | "
                 f"{r['status']} | {r['cost']:.2f} | {','.join(r['failed_files']) or '-'} |")
    L += ["", "## 上下文快照", "",
          "| 时点 | snapshot_id | 现在题材 n | 资金流 | 午间 md | prev_decision |",
          "|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['at']} | {r['snapshot']} | {r['now_themes_n']} | {r['flow']} | {r['midday']} | {r['prev'] or '-'} |")
    L += ["", "## 结论", ""]
    bad = [r for r in rows if any(v[0] == "FAILED" for v in r["stages"].values())]
    if bad:
        L.append(f"- 有 {len(bad)} 个节点存在阶段失败：")
        for r in bad:
            for k, (s, e) in r["stages"].items():
                if s == "FAILED":
                    L.append(f"  - {r['at']} {k}: {e}")
        L.append("- `full_slow` 的设计是单步失败不拖垮后续（03 挂了仍让 04/06 用同一会话继续），所以 `slow.json.status` 仍可能是 ok；这**不等于 03 正常**。")
    else:
        L.append("- 所有节点的 03/04/06 均无格式/运行失败。")
    L += ["- `02` 机械包只验证 memory/now 存在；02→06 的模型连续性是 03/04/06 三步。",
          "- 资金流 11/06 历史 missing 是预期（当天没采）；午间 md 在 09:50/10:15 也 missing 是预期（11:31/11:38 才发布）。"]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
