# -*- coding: utf-8 -*-
"""replay_window.py — as-of 窗口回放（零 token；2026-11-07 用户令）

用途：拿一个 skill/票，从开盘 09:15 到 10:15 按分钟重建“当时能看到什么”，
      检查同一 as_of 的 book / minute / mood / theme / flow / signal 是否连贯、是否有未来数据；
      再在指定节点构建完整 01+02 pack（不调模型），看 skill 真正会读到什么。

用法：
  python replay_window.py --date 2026-11-06 --from 09:15 --to 10:15 --code 002708 \
      --skill liuyiqing --packs 09:20,09:30,09:35,09:41,09:45,10:00,10:15
产物：
  results/_live/<day>/replay/window_<from>_<to>.json  每分钟快照
  results/_live/<day>/replay/packs/<at>.json          指定节点的完整 pack（无 prompt）
  docs/review/asof_replay_<day>_<from>_<to>.md        人看的报告
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = ROOT / "results" / "_live"
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "scripts" / "ontology" / "knowledge"),
                str(ROOT / "scripts" / "chain"), str(ROOT / "scripts" / "utils" / "lib")]
import world_snapshot as WS  # noqa: E402


def _mins(a, b):
    t = dt.datetime.strptime(a, "%H:%M")
    end = dt.datetime.strptime(b, "%H:%M")
    out = []
    while t <= end:
        out.append(t.strftime("%H:%M"))
        t += dt.timedelta(minutes=1)
    return out


def _row(day, at, code):
    w = WS.snapshot(day, at + ":00", code, persist=False, include_book=True)
    now = w.get("now") or {}
    b = (now.get("book") or {}).get("value") or {}
    m = now.get("minute") or {}
    mo = (now.get("mood") or {}).get("value") or {}
    ix = (now.get("index") or {}).get("value") or {}
    sg = now.get("signals") or {}
    th = now.get("themes") or {}
    fl = now.get("flow") or {}
    return {"at": at, "as_of": w.get("as_of"), "snapshot_id": w.get("snapshot_id"),
            "book": {"p": b.get("p"), "t": (now.get("book") or {}).get("t"), "age_s": (now.get("book") or {}).get("age_s")},
            "minute": {"last_bar": m.get("last_bar"), "close": m.get("last_close"), "quality": m.get("quality"), "count": m.get("count")},
            "index": {"t": (now.get("index") or {}).get("t"), "pct": ix.get("pct")},
            "mood": {"t": (now.get("mood") or {}).get("t"), "zt": mo.get("zt"), "rise": mo.get("rise"), "avg": mo.get("avg"),
                     "age_s": (now.get("mood") or {}).get("age_s")},
            "signals": {"count": sg.get("subject_count"), "by_type": sg.get("subject_by_type"),
                        "last": (sg.get("subject") or [{}])[-1].get("t") if sg.get("subject") else None},
            "themes": {"t": th.get("t"), "top_exact": (th.get("top_exact") or {}).get("theme"),
                       "top_concept": (th.get("top_concept") or {}).get("concept"),
                       "top_concept_n": (th.get("top_concept") or {}).get("n")},
            "flow": {"t": fl.get("t"), "quality": fl.get("quality"),
                     "top_in": (((fl.get("concept") or {}).get("in") or [{}])[0].get("name"))},
            "missing": w.get("missing"), "stale": w.get("stale")}


def _fmt(x):
    return "-" if x is None else str(x)


def run(day, start, end, code, skill, pack_times, step=1):
    outdir = LIVE / day / "replay"
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for hm in _mins(start, end)[::max(1, step)]:
        rows.append(_row(day, hm, code))
    (outdir / f"window_{start.replace(':', '')}_{end.replace(':', '')}.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    # 关键断言：任何源 t 不得晚于 as_of；分钟/信号随时间单调
    errs = []
    for r in rows:
        for key in ("book", "minute", "mood", "index", "themes", "flow"):
            t = (r.get(key) or {}).get("t")
            if t and str(t)[:8] > r["at"] + ":00":
                errs.append(f"{r['at']} {key}.t={t} > as_of")
    sig_prev = -1
    for r in rows:
        n = (r.get("signals") or {}).get("count") or 0
        if n < sig_prev:
            errs.append(f"{r['at']} signals count {n} < {sig_prev}")
        sig_prev = n

    packs = []
    if pack_times:
        from store import KnowledgeStore
        from mentor_consult import build_pack
        st = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
        try:
            for hm in [x.strip() for x in pack_times.split(",") if x.strip()]:
                at = hm if len(hm) > 5 else hm + ":00"
                try:
                    p = build_pack(st, skill, code, "窗口回放：给当前BS点位、条件、置信和失效点；按账户等比例仓位", day, at)
                    pdoc = outdir / "packs" / f"{hm.replace(':', '')}.json"
                    pdoc.parent.mkdir(parents=True, exist_ok=True)
                    pdoc.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
                    ms = p.get("market_state") or {}
                    now = ms.get("now") or {}
                    packs.append({"at": at, "snapshot_id": p.get("snapshot_id"),
                                  "pack_kb": round(len(json.dumps(p, ensure_ascii=False).encode()) / 1024, 1),
                                  "memory_zt": ((ms.get("memory") or {}).get("market") or {}).get("zt"),
                                  "now_mood_zt": (((now.get("mood") or {}).get("value")) or {}).get("zt"),
                                  "now_themes": [f"#{x.get('rank')}{x.get('theme')}{x.get('n')}" for x in
                                                 ((now.get("themes") or {}).get("ranked_exact") or [])],
                                  "now_theme": ((now.get("themes") or {}).get("top_exact") or {}).get("theme"),
                                  "now_flow": (now.get("flow") or {}).get("quality"),
                                  "signals": ((now.get("signals") or {}).get("subject_by_type")),
                                  "prev_decision": (p.get("prev_decision") or {}).get("decision", {}).get("decision_id"),
                                  "missing": (p.get("retrieval") or {}).get("missing")})
                except Exception as e:   # noqa: BLE001
                    packs.append({"at": at, "error": f"{type(e).__name__}: {e}"})
        finally:
            st.close()

    # 人看的报告
    md = [f"# as-of 窗口回放 {day} {start}–{end}（{skill} / {code}）", "",
          f"- 每分钟重跑 WorldSnapshot；**不调用模型**。快照数 {len(rows)}；断言错误 {len(errs)}。",
          f"- 原始：`{outdir / f'window_{start.replace(chr(58), '')}_{end.replace(chr(58), '')}.json'}`", ""]
    if errs:
        md += ["## 断言错误", ""] + [f"- {e}" for e in errs] + [""]
    md += ["## 每分钟（每 5 分钟抽一行）", "",
           "| 时刻 | book | 1m最后bar | 指数% | mood(zt/涨/均) | mood_t | 信号数 | 题材top(精确/拆分) | 资金流 | missing |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows):
        if i % 5 and i != len(rows) - 1:
            continue
        md.append(f"| {r['at']} | {_fmt(r['book']['p'])}@{_fmt(r['book']['t'])} | {_fmt(r['minute']['last_bar'])}/{_fmt(r['minute']['close'])} | "
                  f"{_fmt(r['index']['pct'])} | {_fmt(r['mood']['zt'])}/{_fmt(r['mood']['rise'])}/{_fmt(r['mood']['avg'])} | {_fmt(r['mood']['t'])} | "
                  f"{_fmt(r['signals']['count'])} | {_fmt(r['themes']['top_exact'])}/{_fmt(r['themes']['top_concept'])}({_fmt(r['themes']['top_concept_n'])}) | "
                  f"{_fmt(r['flow']['quality'])} | {','.join(r['missing'] or []) or '-'} |")
    if packs:
        md += ["", "## 指定节点完整 pack（01+02，不调模型）", "",
               "| 时刻 | pack KB | memory_zt | now_zt | now题材(强弱n) | 资金流 | 信号 | prev_decision | missing |",
               "|---|---|---|---|---|---|---|---|---|"]
        for p in packs:
            if p.get("error"):
                md.append(f"| {p['at']} | ERR | | | | | | | {p['error']} |")
            else:
                md.append(f"| {p['at']} | {p['pack_kb']} | {_fmt(p['memory_zt'])} | {_fmt(p['now_mood_zt'])} | {' / '.join(p.get('now_themes') or []) or '-'} | "
                          f"{_fmt(p['now_flow'])} | {_fmt(p['signals'])} | {_fmt(p['prev_decision'])} | {','.join(p['missing'] or []) or '-'} |")
    md += ["", "## 口径", "",
           "- `mood`/`themes` 是 5 分钟快照，09:33 看到的是 09:30:45；每条都带 t。",
           "- `flow` 是东财行业/概念板块资金流，5 分钟一次；11/06 历史没有采，显示 missing 是正确行为。",
           "- `book` 是 3 秒盘口；`minute` 是 1 分钟完整 bar；两者时间不同，不伪装成同一秒。",
           "- 回放只读历史文件，不写正式 pack/thread/ledger。",
           "- **注意**：pack 表的 `prev_decision` 用正式 ledger/thread 现存记录；11/06 09:41 旧 ledger 行的 `decision_at` 是回填的 09:41:01，"
           "真实送达是 09:45:30。严格按送达时间看连续性的，用 `replay_nodes.py --seed 09:41`（09:45 为 null，09:50 才出现）。"]
    report = ROOT / "docs" / "review" / f"asof_replay_{day}_{start.replace(':', '')}_{end.replace(':', '')}.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(md), encoding="utf-8")
    return {"rows": len(rows), "errors": errs, "packs": packs, "report": str(report)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--from", dest="start", default="09:15")
    ap.add_argument("--to", dest="end", default="10:15")
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--code", default="002708")
    ap.add_argument("--skill", default="liuyiqing")
    ap.add_argument("--packs", default="")
    a = ap.parse_args()
    r = run(a.date, a.start, a.end, a.code, a.skill, a.packs, a.step)
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in r.items() if k != "packs"}, ensure_ascii=False, indent=1))
    print("packs:", json.dumps(r["packs"], ensure_ascii=False, indent=1)[:4000])


if __name__ == "__main__":
    main()
