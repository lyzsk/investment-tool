# -*- coding: utf-8 -*-
"""build_kline_similar.py — 盯盘池的相似 K 线预计算(11/8 建, 零 token)

用户 11/8: K 线相似度要从多个维度看; 但盘中不能每个信号实时跑全市场 KNN, 只能覆盖盯盘池。
本脚本盘后对盯盘池每只票, 用它自己过去 60 天的分钟路径找最像的 K 段, 看"走到这一步之后"的
最高/最低/收盘分布; 存 results/_live/kline_similar_<D>.json, 盘中 signal_grade 查表。

维度:
  纯形状: kline_similarity.shape_vector/distance (engine 层, 无业务)
  同票历史: 每只票自己的路径(先跑通; 下一步加同题材/同板高/同龙虎榜的跨票匹配)
用法:
  python build_kline_similar.py --date 2026-11-06 --codes 603657,002343
  python build_kline_similar.py --date 2026-11-06 --pool
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "engine" / "decide"))
import kline_similarity as KS  # noqa: E402

MPATH = ROOT / "downloads" / "quotes" / "stock" / "minute_path"
MKT = ROOT / "downloads" / "market"
LIVE = ROOT / "results" / "_live"
_LIVE_MIN = {}


def _sym(code):
    return ("sh" if str(code).startswith(("6", "9", "5", "11")) else "bj" if str(code).startswith(("4", "8")) else "sz") + str(code)


def _live_bars(day):
    """当天 live 1 分钟 bar（kline_minute_live.jsonl），按 symbol 缓存。"""
    if day in _LIVE_MIN:
        return _LIVE_MIN[day]
    f = MKT / day / "kline_minute_live.jsonl"
    out = {}
    if f.exists():
        try:
            for line in f.open(encoding="utf-8", errors="replace"):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                s = str(r.get("symbol") or "")
                t = str(r.get("barTime") or "")
                c = r.get("close")
                if s and t and c:
                    out.setdefault(s, {})[t[11:16]] = float(c)
        except OSError:
            pass
    _LIVE_MIN[day] = out
    return out


def _prev_close(code, day):
    f = MKT / day / "kline_day.jsonl"
    if not f.exists():
        return None
    sym = _sym(code)
    try:
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get("symbol")) == sym:
                return float(r.get("preClose") or 0) or None
    except OSError:
        pass
    return None


def live_prefix(code, day, at, n=240):
    """从当天 live 分钟 bar 取 截至 at 的路径前缀（09:30 起，午休压缩）。
    返回 (day, prev, p)；p 长度 n，缺失分钟前向填充。样本 <10 点返回 None。"""
    bars = _live_bars(day).get(_sym(code)) or {}
    prev = _prev_close(code, day)
    if not bars or not prev:
        return None
    # 09:30~11:30 = 121 点；13:00~15:00 = 120 点；对应 minute_path 的 240 点口径
    times = []
    for i in range(121):
        times.append(f"{9 + (30 + i) // 60:02d}:{(30 + i) % 60:02d}")
    for i in range(120):
        m = 13 * 60 + 1 + i   # 13:01~15:00；14:00 落在 180，和 AT_IDX 对齐
        times.append(f"{m // 60:02d}:{m % 60:02d}")
    tgt = times[:n]
    cut = tgt.index(at) + 1 if at in tgt else len(tgt)
    p, last = [], prev
    for t in tgt[:cut]:
        if t in bars:
            last = bars[t]
        p.append(round(last, 3))
    if len(p) < 10:
        return None
    # 只保留到 at；one() 只取 [:t]，补齐不重要，但保持长度便于复用
    p = (p + [p[-1]] * n)[:n]
    return day, prev, p
OUT = LIVE / "kline_similar.json"
# MINUTE_PATH 的 p 是 240 点: 09:30~11:30(120) + 13:00~15:00(120), 午休压缩
AT_IDX = {"10:00": 30, "10:30": 60, "11:30": 120, "14:00": 180}


def load_paths(codes, before):
    """只读目标 code 的历史分钟路径(控制内存); → {code: [(d, prev, p)]}"""
    out = {c: [] for c in codes}
    for f in sorted(MPATH.glob("*.jsonl")):
        if f.stem > before:   # 包含当天(要取当前路径), 匹配时再排除当天
            continue
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            c = str(r.get("code") or "")
            if c not in out:
                continue
            p = r.get("p") or []
            if r.get("prev") and len(p) == 240:
                out[c].append((r["d"], float(r["prev"]), p))
    return out


def dist(a, b):
    return KS.distance(KS.shape_vector(a), KS.shape_vector(b))


def peers_of(code, D, maxn=20):
    """同题材 peers(11/8: 相似 K 线不只看同票历史, 还要看同题材/同板高)"""
    p = MKT / D / "mood.jsonl"
    if not p.exists():
        return []
    last = None
    try:
        for line in p.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("up"):
                last = r
    except OSError:
        return []
    if not last:
        return []
    mine = set()
    for row in last.get("up") or []:
        if str(row[0]) == code and len(row) > 3 and row[3]:
            mine |= set(str(row[3]).split("+"))
    if not mine:
        return []
    out = []
    for row in last.get("up") or []:
        c = str(row[0])
        if c == code or c[:2] in ("11", "12") or len(row) <= 3 or not row[3]:
            continue
        if mine & set(str(row[3]).split("+")):
            out.append(c)
    return out[:maxn]


def one(code, date, at, hist, peer_hist=None, k=10, cur_override=None):
    t = AT_IDX.get(at)
    if not t:
        return {"err": f"at 只支持 {list(AT_IDX)}"}
    cur = cur_override or next((x for x in hist if x[0] == date), None)
    if not cur:
        return {"err": f"没有 {code} {date} 的分钟路径"}
    q = cur[2][:t]
    cand = [(code, d, p) for d, prev, p in hist if d < date and len(p) >= 240]
    for pc, ph in (peer_hist or {}).items():
        if pc == code:
            continue
        cand += [(pc, d, p) for d, prev, p in ph if d < date and len(p) >= 240]
    matches = KS.match(q, [(f"{pc}|{d}", p[:t]) for pc, d, p in cand], k=k)
    if not matches:
        return {"code": code, "D": date, "at": at, "样本": len(cand), "err": "历史相似样本不足"}
    rows = []
    by_key = {f"{pc}|{d}": (pc, d, p) for pc, d, p in cand}
    for key, distv in matches:
        pc, d, p = by_key[key]
        rest = p[t:]
        rows.append({"code": pc, "d": d, "peer": pc != code, "dist": round(distv, 3),
                     "之后最高": round((max(rest) / p[t - 1] - 1) * 100, 2),
                     "之后最低": round((min(rest) / p[t - 1] - 1) * 100, 2),
                     "到收盘": round((p[-1] / p[t - 1] - 1) * 100, 2)})
    def dist_of(key):
        v = sorted(r[key] for r in rows)
        if not v:
            return None
        return {"n": len(v), "中位": v[len(v) // 2], "P25": v[len(v) // 4],
                "P75": v[len(v) * 3 // 4], ">0比例": round(sum(1 for x in v if x > 0) / len(v), 2)}
    return {"code": code, "D": date, "at": at, "样本": len(cand), "K": len(rows),
            "此刻相对昨收": round((q[-1] / cur[1] - 1) * 100, 2),
            "之后最高": dist_of("之后最高"), "之后最低": dist_of("之后最低"),
            "到收盘": dist_of("到收盘"), "最像的5天": rows[:5]}


def _j(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pool_codes(date):
    """live v2 没有 live_*/paper_* must_state；从计划/聚焦/种子池取候选。"""
    codes = set()
    d = LIVE / date
    for f in list(d.glob("live_*/must_state.json")) + list(d.glob("paper_*/must_state.json")):
        try:
            w = json.loads(f.read_text(encoding="utf-8")).get("watch") or {}
            codes.update(w.keys() if isinstance(w, dict) else w)
        except (OSError, ValueError):
            pass
    pf = _j(d / "premarket_focus.json")
    for k in ("right", "left", "t1", "t0"):
        for x in pf.get(k) or []:
            if x.get("code"):
                codes.add(str(x["code"]))
    zp = _j(d / "zixuan_plan.json")
    for t in zp.get("themes") or []:
        for s in t.get("stocks") or []:
            if s.get("code"):
                codes.add(str(s["code"]))
    for g in zp.get("card") or []:
        for c in g.get("codes") or []:
            codes.add(str(c))
    ws = _j(d / "watch_seed.json")
    for k in ("seed", "manual"):
        for x in ws.get(k) or []:
            if x.get("code"):
                codes.add(str(x["code"]))
    return sorted(c for c in codes if c[:1] in ("0", "3", "6") and len(c) == 6)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--codes", default="")
    ap.add_argument("--pool", action="store_true")
    ap.add_argument("--at", default="10:00")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--peers", action="store_true", help="加同题材 peers 的历史路径")
    ap.add_argument("--live", action="store_true", help="盘中模式：当天前缀取 kline_minute_live（不要求 minute_path[D]）")
    a = ap.parse_args()
    codes = [c.strip() for c in a.codes.split(",") if c.strip()] or (pool_codes(a.date) if a.pool else [])
    if not codes:
        print("没有 codes; 用 --codes 或 --pool")
        return
    peer_map = {c: peers_of(c, a.date) if a.peers else [] for c in codes}
    all_codes = set(codes) | {p for ps in peer_map.values() for p in ps}
    hist = load_paths(all_codes, a.date)
    out = {"D": a.date, "at": a.at, "peers": a.peers, "live": a.live, "codes": {}}
    for c in codes:
        ph = {p: hist[p] for p in peer_map[c] if p in hist}
        cur = live_prefix(c, a.date, a.at) if a.live else None
        if a.live and not cur:
            r = {"err": f"没有 {c} {a.date} {a.at} 的 live 分钟前缀"}
        else:
            r = one(c, a.date, a.at, hist.get(c) or [], ph, a.k, cur_override=cur)
        out["codes"][c] = r
        if "err" in r:
            print(c, "ERR", r["err"])
        else:
            print(c, f"样本{r['样本']} 之后最高中位{r['之后最高']['中位']:+.2f}% "
                     f"最低中位{r['之后最低']['中位']:+.2f}% 到收盘中位{r['到收盘']['中位']:+.2f}%")
    OUT.with_name(f"kline_similar_{a.date}_{a.at.replace(':','')}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[written] results/_live/kline_similar_{a.date}_{a.at.replace(':','')}.json")


if __name__ == "__main__":
    main()
