# -*- coding: utf-8 -*-
"""theme_board.py — 主题面板（2026-11-05 用户令；零 token；1~5 分钟刷新）

读：downloads/market/<日>/mood.jsonl（财联社/东财涨停池：代码/名/连板/题材/首封时刻 + 涨停/炸板/封板率）
     downloads/ontology/theme_tree.json（方向 → 大簇 → 子簇）
出：方向 / 大簇 / 子簇 / 龙头 / 跟风 / 情绪；JSON + 深色 HTML（results/_live/<日>/theme_board.html）
给模型：brief(day, at) → 一段紧凑文字（盘中按需读；模型调用时 world_snapshot.market_brief 已带动态市况，不再固定 09:35/10:30/14:30 喂）
用法：
  python scripts/ontology/knowledge/theme_board.py --date 2026-11-05 [--at 1030] [--json|--brief|--html]
  python scripts/ontology/knowledge/theme_board.py --test
"""
import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MKT = ROOT / "downloads" / "market"
LIVE = ROOT / "results" / "_live"
sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))

SPLIT = re.compile(r"[+＋/、,，;；]")
EMO_ORDER = ["强", "中", "弱"]


def _rows(day, at=None):
    """读 mood.jsonl ≤ at 的快照；返回 (last, 30 分钟前的那条)"""
    p = MKT / day / "mood.jsonl"
    if not p.exists():
        return None, None
    cut = f"{at[:2]}:{at[2:]}:59" if at and len(at) == 4 else "99:99:99"
    snaps = []
    for line in p.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if str(r.get("t") or "") <= cut:
            snaps.append(r)
    if not snaps:
        return None, None
    last = snaps[-1]
    prev = None
    lt = str(last.get("t") or "09:30:00")
    for r in reversed(snaps[:-1]):
        rt = str(r.get("t") or "09:00:00")
        if _minute(lt) - _minute(rt) >= 25:
            prev = r
            break
    return last, prev


def _minute(t):
    try:
        h, m = str(t).split(":")[:2]
        return int(h) * 60 + int(m)
    except (TypeError, ValueError):
        return 0


def _alias_index():
    """[(别名, 大簇)]；按长度降序。匹配规则：先精确，再长度 ≥3 的包含（防 "AI" 这种两字词乱命中）。"""
    import theme_tree as TT
    pairs = {}
    for canon, alist in TT.ALIASES.items():
        for a in alist:
            pairs.setdefault(re.sub(r"\s+", "", a), canon)
    return sorted(pairs.items(), key=lambda kv: -len(kv[0]))


def _cluster_of(row, idx, clusters, day):
    """题材串 → (大簇, 子簇)；先按 why 的每段匹配别名，再退回 theme_tree.of(code)。"""
    import theme_tree as TT
    why = str(row[3] if len(row) > 3 else "")
    parts = [re.sub(r"\s+", "", p) for p in SPLIT.split(why)]
    parts = [p for p in parts if p]
    alias = dict(idx)
    for p in parts:                       # ① 精确命中
        if p in alias:
            return alias[p], _sub_of(alias[p], p)
    for p in parts:                       # ② 包含命中（≥3 字，且别名也 ≥3 字）
        if len(p) < 3:
            continue
        for a, canon in idx:
            if len(a) >= 3 and (a in p or p in a):
                return canon, _sub_of(canon, p)
    info = TT.of(str(row[0]), day)        # ③ 按代码的产业归属
    c = TT.canonical(info.get("cluster"))
    if c and (c in clusters or c in TT.CLUSTER_DIRECTION):
        return c, info.get("sub")
    return "其他", None


def _sub_of(cluster, token):
    import theme_tree as TT
    for s in TT.subclusters(cluster):
        sn = re.sub(r"\s+", "", s)
        if sn and (sn == token or sn in token or token in sn):
            return s
    return None


def board(day, at=None):
    import theme_tree as TT
    last, prev = _rows(day, at)
    if not last:
        return {}
    tree = {c["cluster"]: c for c in TT.load()["tree"]}
    clusters = set(tree)
    idx = _alias_index()
    up = last.get("up") or []
    agg = defaultdict(list)
    for r in up:
        c, sub = _cluster_of(r, idx, clusters, day)
        agg[c].append({"code": r[0], "name": str(r[1]).strip(), "lb": int(r[2] or 1),
                       "why": str(r[3] or "").strip(), "time": str(r[4] or ""), "sub": sub})
    out = []
    for c, rows in agg.items():
        rows.sort(key=lambda x: (-x["lb"], x["time"] or "99:99"))
        subs = Counter(x["sub"] for x in rows if x["sub"])
        out.append({
            "cluster": c,
            "direction": TT.direction_of(c),
            "n": len(rows),
            "max_lb": rows[0]["lb"],
            "leader": rows[0],
            "followers": rows[1:5],
            "subs": [{"sub": s, "n": n} for s, n in subs.most_common(4)],
        })
    out.sort(key=lambda x: (-x["n"], -x["max_lb"]))
    dirs = defaultdict(lambda: {"n": 0, "clusters": []})
    for c in out:
        d = dirs[c["direction"]]
        d["n"] += c["n"]
        d["clusters"].append(c["cluster"])
    directions = [{"direction": k, "n": v["n"], "clusters": v["clusters"]}
                  for k, v in sorted(dirs.items(), key=lambda kv: -kv[1]["n"])]
    zt, seal = last.get("zt"), last.get("seal")
    emo = "强" if (zt or 0) >= 40 and (seal or 0) >= 70 else "弱" if (seal or 0) < 50 or (zt or 0) < 20 else "中"
    d_zt = (zt - prev.get("zt")) if prev and prev.get("zt") is not None and zt is not None else None
    d_seal = (seal - prev.get("seal")) if prev and prev.get("seal") is not None and seal is not None else None
    return {
        "day": day, "at": str(last.get("t") or "")[:5],
        "mood": {"zt": zt, "zb": last.get("zb"), "seal": seal, "dt": last.get("dt"),
                 "rise": last.get("rise"), "fall": last.get("fall"), "avg": last.get("avg"),
                 "ladder": last.get("ladder"), "top": last.get("top"),
                 "d_zt_30m": d_zt, "d_seal_30m": d_seal,
                 "emotion": emo},
        "directions": directions, "clusters": out,
    }


def brief(day, at=None):
    b = board(day, at)
    if not b:
        return ""
    m = b["mood"]
    L = [f"主题面板 {b['at']} | 涨停{m.get('zt')} 炸板{m.get('zb')} 封板率{m.get('seal')}% 均{m.get('avg')}% "
         f"情绪{m.get('emotion')}" + (f" (30分钟 {m['d_zt_30m']:+d}涨停/{m['d_seal_30m']:+d}封板率)" if m.get("d_zt_30m") is not None else "")]
    for d in b["directions"][:4]:
        cs = "、".join(d["clusters"][:4])
        L.append(f"{d['direction']}({d['n']}): {cs}")
    for c in b["clusters"][:6]:
        ld = c["leader"]
        subs = "/".join(f"{s['sub']}{s['n']}" for s in c["subs"][:3])
        L.append(f"{c['cluster']}({c['n']}·最高{c['max_lb']}板) 龙头 {ld['name']} {ld['lb']}板 {ld['time']}"
                 + (f" | {subs}" if subs else ""))
    return "\n".join(L)


def render_html(day, at=None):
    b = board(day, at)
    if not b:
        return "<html><body style='background:#0d1117;color:#c9d1d9'>无数据</body></html>"
    m = b["mood"]
    ecolor = {"强": "#3fb950", "中": "#d29922", "弱": "#f85149"}.get(m.get("emotion"), "#8b949e")
    rows = []
    for c in b["clusters"]:
        ld = c["leader"]
        subs = "·".join(f"{s['sub']} {s['n']}" for s in c["subs"]) or "—"
        follows = "、".join(f"{x['name']}({x['lb']}板)" for x in c["followers"]) or "—"
        rows.append(
            f"<tr><td class='cl'>{c['cluster']}<span class='dir'>{c['direction']}</span></td>"
            f"<td class='num'>{c['n']}</td><td class='num'>{c['max_lb']}</td>"
            f"<td class='lead'>{ld['name']}<span class='tm'>{ld['time']}</span></td>"
            f"<td class='fol'>{follows}</td><td class='sub'>{subs}</td></tr>")
    dirs = " ".join(f"<span class='chip'>{d['direction']} <b>{d['n']}</b></span>" for d in b["directions"])
    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="60">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>主题面板 {day} {b['at']}</title>
<style>
:root{{color-scheme:dark}}
body{{margin:0;padding:16px;background:#0d1117;color:#c9d1d9;font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}
h1{{font-size:18px;margin:0 0 4px}} .sub{{color:#8b949e;font-size:12px}}
.mood{{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}}
.chip{{background:#161b22;border:1px solid #30363d;border-radius:16px;padding:3px 10px;font-size:13px}}
.chip b{{color:#e6edf3}} .emo{{color:{ecolor};font-weight:700}}
table{{width:100%;border-collapse:collapse;margin-top:8px}}
th,td{{padding:7px 8px;border-bottom:1px solid #21262d;text-align:left;vertical-align:top}}
th{{color:#8b949e;font-weight:500;font-size:12px}}
.cl{{font-weight:700;color:#e6edf3;white-space:nowrap}} .dir{{display:block;color:#8b949e;font-size:11px;font-weight:400}}
.num{{text-align:right;font-variant-numeric:tabular-nums;color:#e6edf3}}
.lead{{color:#3fb950;white-space:nowrap}} .tm{{color:#8b949e;font-size:11px;margin-left:6px}}
.fol{{color:#c9d1d9}} .sub{{color:#8b949e;font-size:12px;white-space:nowrap}}
.top{{color:#8b949e;font-size:12px;margin-top:10px}}
@media(max-width:640px){{.fol,.sub{{display:none}}}}
</style></head><body>
<h1>主题面板 {day} <span class="sub">{b['at']} 刷新 · 60 秒自动</span></h1>
<div class="mood">
<span class="chip">情绪 <span class="emo">{m.get('emotion')}</span></span>
<span class="chip">涨停 <b>{m.get('zt')}</b></span>
<span class="chip">炸板 <b>{m.get('zb')}</b></span>
<span class="chip">封板率 <b>{m.get('seal')}%</b></span>
<span class="chip">涨/跌 <b>{m.get('rise')}/{m.get('fall')}</b></span>
<span class="chip">均涨 <b>{m.get('avg')}%</b></span>
</div>
<div>{dirs}</div>
<table><thead><tr><th>大簇</th><th>涨停</th><th>最高</th><th>龙头</th><th>跟风</th><th>子簇</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<div class="top">最高板: {m.get('top')} · 梯队: {m.get('ladder')} · 来源: 涨停池(财联社/东财) + theme_tree</div>
</body></html>"""


def write(day, at=None):
    d = LIVE / day
    d.mkdir(parents=True, exist_ok=True)
    b = board(day, at)
    if not b:
        return None
    (d / "theme_board.json").write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "theme_board.html").write_text(render_html(day, at), encoding="utf-8")
    return b


def step(D):
    """挂 collect_panel 循环：有新的 mood 快照才重写（1~5 分钟），零 token。"""
    p = MKT / D / "mood.jsonl"
    if not p.exists():
        return
    last_t = ""
    for line in p.open(encoding="utf-8"):
        try:
            last_t = json.loads(line).get("t") or last_t
        except ValueError:
            pass
    st_f = LIVE / D / "theme_board.state"
    old = st_f.read_text(encoding="utf-8").strip() if st_f.exists() else ""
    if last_t and last_t == old:
        return
    if write(D):
        st_f.parent.mkdir(parents=True, exist_ok=True)
        st_f.write_text(str(last_t), encoding="utf-8")


def selftest():
    b = board("2026-11-05")
    assert b and b["clusters"], "没有主题聚合"
    assert b["mood"]["zt"], "没有涨停数"
    top = b["clusters"][0]
    assert top["n"] >= 3 and top["leader"]["name"], top
    txt = brief("2026-11-05")
    assert "主题面板" in txt and "龙头" in txt
    html = render_html("2026-11-05")
    assert "#0d1117" in html and "龙头" in html
    print(txt)
    print(f"\nTHEME_BOARD SELFTEST PASS: {len(b['clusters'])} 大簇 / {len(b['directions'])} 方向")
    print("龙头:", top["cluster"], top["leader"]["name"], top["leader"]["lb"], "板", "| 跟风:",
          "、".join(x["name"] for x in top["followers"][:3]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--at", default=None, help="HHMM, 回看某时刻")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--html", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.test:
        selftest()
        return
    day = a.date or dt.date.today().isoformat()
    if a.write:
        b = write(day, a.at)
        if b:
            print("theme_board: %d 大簇 → %s" % (len(b["clusters"]), LIVE / day / "theme_board.html"))
        else:
            print("theme_board: 无数据")
    elif a.brief:
        print(brief(day, a.at))
    elif a.html:
        print(render_html(day, a.at))
    else:
        print(json.dumps(board(day, a.at), ensure_ascii=False, indent=1) if a.json else brief(day, a.at))


if __name__ == "__main__":
    main()
