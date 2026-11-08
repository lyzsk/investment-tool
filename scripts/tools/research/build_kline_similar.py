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


def one(code, date, at, hist, peer_hist=None, k=10):
    t = AT_IDX.get(at)
    if not t:
        return {"err": f"at 只支持 {list(AT_IDX)}"}
    cur = next((x for x in hist if x[0] == date), None)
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


def pool_codes(date):
    codes = set()
    d = LIVE / date
    for f in list(d.glob("live_*/must_state.json")) + list(d.glob("paper_*/must_state.json")):
        try:
            w = json.loads(f.read_text(encoding="utf-8")).get("watch") or {}
            codes.update(w.keys() if isinstance(w, dict) else w)
        except (OSError, ValueError):
            pass
    return sorted(c for c in codes if c[:1] in ("0", "3", "6"))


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
    a = ap.parse_args()
    codes = [c.strip() for c in a.codes.split(",") if c.strip()] or (pool_codes(a.date) if a.pool else [])
    if not codes:
        print("没有 codes; 用 --codes 或 --pool")
        return
    peer_map = {c: peers_of(c, a.date) if a.peers else [] for c in codes}
    all_codes = set(codes) | {p for ps in peer_map.values() for p in ps}
    hist = load_paths(all_codes, a.date)
    out = {"D": a.date, "at": a.at, "peers": a.peers, "codes": {}}
    for c in codes:
        ph = {p: hist[p] for p in peer_map[c] if p in hist}
        r = one(c, a.date, a.at, hist.get(c) or [], ph, a.k)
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
