# -*- coding: utf-8 -*-
"""review_tzzb_crosscheck.py — 每日复盘提到的票 × tzzb skill 同票/同情境对照（零 token）

用户 11/11 令: 每天复盘加一步——对复盘提到的票，交叉看 tzzb 高手 skill 里的真实操作，
而不是只看当日流水。输出 results/_live/<D>/review_tzzb.md；不写 md/git，不含数量金额。

用法:
  python review_tzzb_crosscheck.py --file C:/Users/admin/Downloads/review_2026-11-11.txt --date 2026-11-11
  python review_tzzb_crosscheck.py --date 2026-11-11          # 读 md ## 复盘
  [--text "..."] [--top 3]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "document" / "md"),
                str(ROOT / "scripts" / "services" / "mentor" / "tzzb")]
import review_mentions_pool as R  # noqa: E402
try:
    import check_md_mentors as CM  # noqa: E402
except Exception:   # noqa: BLE001
    CM = None


def _ledgers():
    p = ROOT / "scripts" / "services" / "mentor" / "tzzb" / "tzzb_ledgers.json"
    if not p.exists():
        p = ROOT / "scripts" / "tzzb" / "tzzb_ledgers.json"
    L = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    if CM:
        try:
            L = CM.filter_enabled(L)
        except Exception:   # noqa: BLE001
            pass
    return L


def _review_text(D, file=None, text=None):
    if text:
        return text
    if file:
        return Path(file).read_text(encoding="utf-8", errors="replace")
    for p in (Path.home() / "Downloads" / f"review_{D}.txt", ROOT / "downloads" / "review" / f"{D}.md"):
        if p.exists():
            return p.read_text(encoding="utf-8", errors="replace")
    return R.md_review_text(D)


def _index_cases(ledgers, codes):
    """一次读每个账本的 cases_auto，按复盘代码索引；避免 代码×账本 重复读 1MB 文件。"""
    idx = {c: [] for c in codes}
    for L in ledgers:
        sid = L.get("skill") or L.get("ledger") or L.get("id")
        if not sid:
            continue
        p = ROOT / "skills" / f"{sid}-skill" / "persona" / "cases_auto.jsonl"
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                o = json.loads(line)
            except ValueError:
                continue
            for c in set(map(str, o.get("codes") or [])) & codes:
                idx[c].append((L, o))
    return idx


def _flow(D, codes):
    p = ROOT / "results" / "_live" / D / "zixuan_plan.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for t in d.get("themes") or []:
        for s in t.get("stocks") or []:
            c = str(s.get("code"))
            if c in codes and s.get("flow"):
                out[c] = s["flow"]
    return out


def _recent(D, codes):
    p = ROOT / "results" / "_live" / D / "mentor_recent.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {c: v for c, v in (d.get("codes") or {}).items() if c in codes}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--file", default=None)
    ap.add_argument("--text", default=None)
    ap.add_argument("--top", type=int, default=3)
    a = ap.parse_args()
    D = a.date or "2026-11-11"
    text = _review_text(D, a.file, a.text)
    hits = R.extract(text, D)           # code -> name
    ledgers = _ledgers()
    cases_idx = _index_cases(ledgers, set(hits))
    flow = _flow(D, set(hits))
    recent = _recent(D, set(hits))
    lines = [f"# {D} 复盘 × tzzb 对照", "",
             f"> 来源: {('--file ' + a.file) if a.file else ('--date md' if not a.text else '--text')}",
             f"> 复盘提到 {len(hits)} 只；只列同票历史操作/当日流水，不含数量金额", ""]
    for code, name in sorted(hits.items(), key=lambda kv: kv[1]):
        lines.append(f"## {name}({code})")
        rows = cases_idx.get(code) or []
        found = False
        by_lid = {}
        for L, o in rows:
            by_lid.setdefault(L.get("ledger") or L.get("skill") or L.get("id"), (L, []))[1].append(o)
        for lid, (L, os_) in by_lid.items():
            found = True
            for o in os_[-a.top:]:
                hyp = o.get("hyp") or {}
                hk = ",".join(list(hyp)[:2]) if isinstance(hyp, dict) else str(hyp)[:60]
                lines.append(f"- {L.get('name') or lid} {o.get('date')} {o.get('time','')} "
                             f"{o.get('side')} {o.get('event')} {('| ' + hk) if hk else ''}")
        if not found:
            lines.append("- 同票历史样本: 无")
        rc = recent.get(code) or {}
        if rc.get("tags"):
            lines.append("- 当日导师流水: " + " / ".join(rc["tags"][:6]))
        fl = flow.get(code) or {}
        if fl:
            bl = sorted({x.get("ledger") for x in fl.get("buys") or []})
            sl = sorted({x.get("ledger") for x in fl.get("sells") or []})
            if bl or sl:
                lines.append("- T 日 top 选手: " + ("买 " + ",".join(bl) if bl else "") + (" 卖 " + ",".join(sl) if sl else ""))
        lines.append("")
    out = ROOT / "results" / "_live" / D / "review_tzzb.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"ok": True, "date": D, "codes": len(hits), "out": str(out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
