# -*- coding: utf-8 -*-
"""mentor/similar.py — 按五维从高手情境样本库检索相似样本（11/2 架构）。

输入 当前票/日期/五维；输出 最相似的 N 条历史样本（含当时动作与结果）。
打分：同票+3 / 同题材+2 / 同票型+2 / 同竞价档+2 / 同主线地位+1 / 同预期方向+1；同票但情境不同必须标差异。
只读样本库，零 token。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "scripts" / "utils" / "lib")]
import support as SUP  # noqa: E402
import available_at as AV  # noqa: E402


def load(ledger):
    f = ROOT / "skills" / f"{ledger}-skill" / "persona" / "samples.jsonl"
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


def _support(ledger, dims, day=None):
    """当前情境的 T+1 获利机会支持度；不设固定 n，按 Beta-Binomial + ESS 报。"""
    rows = load(ledger)
    buys = [r for r in rows if r.get("side") == "BUY" and (r.get("next") or {}).get("profit")
            and (not day or AV.sample_visible(r, day))]   # 11/6 F: 次日结果未在查询日前可见的样本不进统计
    for r in buys:
        r["_hit"] = bool(r["next"]["profit"].get("high_ge_cost"))
    parent = (sum(r["_hit"] for r in buys), len(buys))
    pat = (dims or {}).get("pattern")
    theme = set((dims or {}).get("theme") or [])
    theme_focus, pat_focus = [], []
    for r in buys:
        rd = r.get("dimensions") or {}
        if theme & set(rd.get("theme") or []):
            theme_focus.append(r)
        if pat and rd.get("pattern") == pat:
            pat_focus.append(r)
    if len(theme_focus) >= 5:
        focus, scope = theme_focus, "theme"
    elif len(pat_focus) >= 5:
        focus, scope = pat_focus, "pattern"
    else:
        focus, scope = buys, "parent"
    sup = SUP.summarize(focus, "_hit", parent=parent, asof=day)
    sup["scope"] = scope
    sup["theme_n"], sup["pattern_n"] = len(theme_focus), len(pat_focus)
    return sup


def _known(v):
    return v not in (None, "", [], {}, "无数据", "未知")


def _gate(cur, old):
    """硬门槛：只在两边都有数据时判；当前已知但样本未知 → unknown，不算同情境。"""
    reasons, unknown = [], []
    for key, label in (("pattern", "票型"), ("auction_bin13", "竞价档"), ("mainline_role", "主线"), ("expected_dir", "预期方向")):
        a, b = (cur or {}).get(key), (old or {}).get(key)
        if _known(a) and _known(b) and a != b:
            reasons.append(f"{label}:{b}≠{a}")
        elif _known(a) and not _known(b):
            unknown.append(label)
    ca, cb = set((cur or {}).get("theme") or []), set((old or {}).get("theme") or [])
    if ca and cb and not (ca & cb):
        reasons.append("题材不重叠")
    elif ca and not cb:
        unknown.append("题材")
    return reasons, unknown


def _known_matches(cur, old):
    """已知维度里真正对上的个数（用于 partial_context 的最低门槛，防止只凭票型硬凑）。"""
    k = 0
    for key in ("pattern", "auction_bin13", "mainline_role", "expected_dir"):
        a, b = (cur or {}).get(key), (old or {}).get(key)
        if _known(a) and _known(b) and a == b:
            k += 1
    a, b = set((cur or {}).get("theme") or []), set((old or {}).get("theme") or [])
    if a and b and (a & b):
        k += 1
    return k


def similar(ledger, code, dims, day=None, n=5):
    """dims=dimensions.build 的当前五维；先硬门槛，再打分；无同情境返回空。"""
    dims = dict(dims or {})
    try:   # 五维的 theme 常是“AI”，拓扑里是“文化传媒”；合并后再 gate
        import topology as TOPO
        t = TOPO.compact(code, day) if day else {}
        th = set(dims.get("theme") or []) | set((t.get("theme") or {}).keys())
        if th:
            dims["theme"] = sorted(th)
    except Exception:
        pass
    sup = _support(ledger, dims, day)
    rows = []
    for s in load(ledger):
        if day and s["date"] >= day:
            continue
        if day and not AV.sample_visible(s, day):   # 11/6 F: 样本次日结果 = 查询日或更晚 → 还没发生，不能当相似证据
            continue
        d = s.get("dimensions") or {}
        reasons, unknown = _gate(dims, d)
        rows.append({"s": s, "d": d, "reasons": reasons, "unknown": unknown})
    gated = [x for x in rows if not x["reasons"] and not x["unknown"]]
    scope = "same_context"
    if not gated:
        # 第二层：已知维度不冲突、只有样本缺某些维度 → 允许“部分情境”，但把缺的维度显式带出
        partial = [x for x in rows if not x["reasons"] and x["unknown"]
                   and _known_matches(dims, x["d"]) >= 2]
        if partial:
            gated, scope = partial, "partial_context"
        else:
            # 第三层：同票型弱参考；仍无就不硬凑
            pat = (dims or {}).get("pattern")
            gated = [x for x in rows if pat and x["d"].get("pattern") == pat] if _known(pat) else []
            scope = "pattern_only"
    out = []
    for x in gated:
        s, d = x["s"], x["d"]
        score, same, diff = 0, [], []
        if s["code"] == code:
            score += 3
            same.append("同票")
        else:
            diff.append("非本票")
        for key, w, label in (("theme", 2, "题材"), ("pattern", 2, "票型"), ("auction_bin13", 2, "竞价档"),
                              ("mainline_role", 1, "主线"), ("expected_dir", 1, "预期")):
            cur = dims.get(key)
            old = d.get(key)
            if key == "theme":
                match = bool(set(cur or []) & set(old or []))
            else:
                match = cur is not None and cur == old and cur != "无数据"
            if match:
                score += w
                same.append(label)
            elif cur != old:
                diff.append(f"{label}:{old}≠{cur}")
        if score > 0:
            out.append({"score": score, "same": same, "diff": diff, "unknown": x.get("unknown", []),
                        "support": sup, "gate": scope, "sample": s,
                        "situation_quality": ((s.get("situation") or {}).get("quality")
                                              or ("legacy_no_situation" if "situation" not in s else "unknown"))})
    out.sort(key=lambda x: (-x["score"], x["sample"]["date"]))
    return out[:n]


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))
    import dimensions as DM
    day, code, ledger = sys.argv[1], sys.argv[2], sys.argv[3]
    dims, _ = DM.build(day, code)
    for r in similar(ledger, code, dims, day=day):
        s = r["sample"]
        print(r["score"], s["date"], s["code"], s["side"], s["avg_px"], "同:", r["same"], "异:", r["diff"][:3],
              "结果:", (s.get("next") or {}).get("close"))
