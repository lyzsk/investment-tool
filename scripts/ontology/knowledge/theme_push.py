# -*- coding: utf-8 -*-
"""theme_push.py — 主题异动微信推送（11/5 用户令；阈值 + 冷却，零 token）

规则（宁少勿多，避免刷屏）：
  ① 大簇首次进入前 3 且涨停 ≥5 → 推
  ② 已推过的大簇，涨停比上次推的时候 +3 或更多 → 推
  ③ 封板率 30 分钟内掉 ≥10 个点且涨停 ≥30（退潮预警）→ 推
  冷却：全局 ≥20 分钟一条；同一大簇 ≥40 分钟；每天最多 6 条。
状态：results/_live/<日>/theme_push_state.json
用法：python scripts/ontology/knowledge/theme_push.py --date D [--at HHMM] [--dry] [--force]
挂 collect_panel 循环：theme_push.step(D)（内部每 5 分钟才看一次）
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIVE = ROOT / "results" / "_live"
sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))

GAP_MIN = 20          # 全局冷却
CLUSTER_GAP_MIN = 40  # 同一大簇冷却
MAX_PER_DAY = 6
TOP_N = 3
NEW_MIN_ZT = 5
DELTA_MIN = 3
SEAL_DROP = 10
SEAL_MIN_ZT = 30


def _minute(t):
    try:
        h, m = str(t).split(":")[:2]
        return int(h) * 60 + int(m)
    except (TypeError, ValueError):
        return 0


def _load(day):
    p = LIVE / day / "theme_push_state.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"day": day, "events": [], "last_at": "", "clusters": {}}


def _save(day, st):
    p = LIVE / day / "theme_push_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def evaluate(day, at=None, force=False):
    """→ [(事件类型, 大簇, 文本)], board；不改状态。"""
    import theme_board as TB
    b = TB.board(day, at)
    if not b:
        return [], None
    st = _load(day)
    now = _minute(b["at"])
    now_s = b["at"]
    out = []
    prev_at = st.get("last_at") or ""
    for c in b["clusters"][:TOP_N]:
        n = c["n"]
        last = (st.get("clusters") or {}).get(c["cluster"])
        if n < NEW_MIN_ZT:
            continue
        if last is None:
            out.append(("new", c["cluster"],
                        f"新进前{TOP_N}: {c['cluster']} 涨停{n} 最高{c['max_lb']}板 龙头 {c['leader']['name']} {c['leader']['time']}"))
        elif n - int(last.get("n", 0)) >= DELTA_MIN:
            out.append(("delta", c["cluster"],
                        f"{c['cluster']} 涨停增至{n}(上次推{last.get('n')}) 龙头 {c['leader']['name']}"))
    m = b["mood"]
    if m.get("d_seal_30m") is not None and m["d_seal_30m"] <= -SEAL_DROP and (m.get("zt") or 0) >= SEAL_MIN_ZT:
        out.append(("seal", "", f"封板率 30 分钟掉 {abs(m['d_seal_30m'])} 个点至 {m.get('seal')}% (涨停{m.get('zt')} 炸板{m.get('zb')})"))
    # 冷却过滤（--force 跳过）
    events = st.get("events") or []
    if not force:
        if len(events) >= MAX_PER_DAY:
            return [], b
        if prev_at and now - _minute(prev_at) < GAP_MIN:
            return [], b
    kept = []
    for kind, cluster, txt in out:
        if cluster and not force:
            last_c = (st.get("clusters") or {}).get(cluster) or {}
            if last_c.get("at") and now - _minute(last_c["at"]) < CLUSTER_GAP_MIN:
                continue
        kept.append((kind, cluster, txt))
    return kept, b


def check(day, at=None, dry=False, force=False):
    kept, b = evaluate(day, at, force=force)
    if not kept or not b:
        return []
    st = _load(day)
    m = b["mood"]
    L = [f"主题异动 {b['at']}  涨停{m.get('zt')} 炸板{m.get('zb')} 封板率{m.get('seal')}% 情绪{m.get('emotion')}"]
    L += [x[2] for x in kept]
    L.append("[机械阈值推送 · 非买卖建议 · 数据: 涨停池+theme_tree]")
    msg = "\n".join(L)
    if not dry:
        sys.path.insert(0, str(ROOT / "scripts" / "utils" / "hermes"))
        import wx_send
        wx_send.send(msg, src="theme_board_push", wait=120, verbose=False)
    now_s = b["at"]
    st["last_at"] = now_s
    st.setdefault("events", []).append({"at": now_s, "items": [x[1] or x[0] for x in kept]})
    for kind, cluster, _ in kept:
        if cluster:
            c = (st.setdefault("clusters", {})).setdefault(cluster, {})
            c["n"] = next((x["n"] for x in b["clusters"] if x["cluster"] == cluster), c.get("n", 0))
            c["at"] = now_s
    _save(day, st)
    return kept


def step(D, now=None):
    """挂 collect_panel 循环：每 5 分钟看一次。"""
    now = now or dt.datetime.now()
    if now.strftime("%H%M") < "0925" or now.strftime("%H%M") > "1500":
        return []
    sf = LIVE / D / "theme_push.state"
    stamp = now.strftime("%H:%M")
    try:
        old = sf.read_text(encoding="utf-8").strip()
    except OSError:
        old = ""
    if old and _minute(stamp) - _minute(old) < 5:
        return []
    kept = check(D)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(stamp, encoding="utf-8")
    return kept


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--at", default=None)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    if a.reset:
        _save(a.date, {"day": a.date, "events": [], "last_at": "", "clusters": {}})
        print("theme_push 状态已清空")
        return
    kept = check(a.date, a.at, dry=a.dry, force=a.force)
    print(json.dumps([{"kind": k, "cluster": c, "text": t} for k, c, t in kept], ensure_ascii=False, indent=1) if kept else "无触发")


if __name__ == "__main__":
    main()
