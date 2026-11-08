# -*- coding: utf-8 -*-
"""neg_lib.py — 反例库统一（2026-11-05 TODO 19；零 token）

把三路反例收成一张表，每条都带 source / context / case / analog 血缘：
  tzzb  : downloads/ontology/samples.jsonl 里 label=负 的买入样例（导师真金亏钱）
  UP    : skills/<up>-skill/persona/case_log/*.md 日卡里「买 → 次日收跌」和「卖 → 次日收涨（卖飞）」
  用户  : scripts/dfcf/snapshots/kline_cases/*.json 里「当天看买卖对不对=错」的实盘成交
analog：按情境相似度找 1~2 个正例（tzzb 同板型+箱体+连板；UP 同手法；用户同方向+同区间位置档）
输出：downloads/ontology/negatives.jsonl + docs/research/negatives_index.md
用法：python scripts/ontology/core/neg_lib.py [--limit N]
"""
import argparse
import collections
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SAMPLES = ROOT / "downloads" / "ontology" / "samples.jsonl"
OUT = ROOT / "downloads" / "ontology" / "negatives.jsonl"
MD = ROOT / "docs" / "research" / "negatives_index.md"
CASE = ROOT / "scripts" / "dfcf" / "snapshots" / "kline_cases"

UP_LINE = re.compile(r"-\s*(买|卖|持有)\s+.*?\((\d{6})\).*?\[([^\]]*)\].*?"
                     r"当日 开([+-][\d.]+)% 高([+-][\d.]+)% 低([+-][\d.]+)% 收([+-][\d.]+)%"
                     r".*?结果\(次日\): 收([+-][\d.]+)%")


def _f(x):
    try:
        return float(str(x).replace("+", ""))
    except (TypeError, ValueError):
        return None


def tzzb_negatives():
    pos_by_ctx = collections.defaultdict(list)
    rows = []
    for line in SAMPLES.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        rows.append(r)
        if r.get("label") == "正":
            pos_by_ctx[(r.get("board"), r.get("box"), str(r.get("h")))].append(r["id"])
    out = []
    for r in rows:
        if r.get("label") != "负":
            continue
        ctx = {"board": r.get("board"), "box": r.get("box"), "height": r.get("h"),
               "market": r.get("mkt"), "theme": r.get("theme"), "amplitude_x": r.get("X")}
        analogs = [x for x in pos_by_ctx.get((r.get("board"), r.get("box"), str(r.get("h"))), []) if x != r["id"]][:2]
        out.append({"id": f"tzzb:{r['id']}", "source": "tzzb", "kind": "buy",
                    "case": {"date": r.get("d"), "time": r.get("t"), "code": r.get("code"), "name": r.get("name"),
                             "price": r.get("px"), "mentor": r.get("mentor"), "skill": r.get("skill")},
                    "context": ctx,
                    "result": {"c1": r.get("c1"), "c2": r.get("c2"), "c3": r.get("c3"),
                               "h1": r.get("h1"), "h2": r.get("h2"), "h3": r.get("h3"),
                               "exit": r.get("exit"), "exit_pnl": r.get("exit_pnl")},
                    "analog": analogs, "lesson": ""})
    return out


def up_negatives():
    out, pos = [], collections.defaultdict(list)
    for f in sorted((ROOT / "skills").glob("*-skill/persona/case_log/20??-??.md")):
        up = f.parts[-4].replace("-skill", "")
        day = None
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^###\s+(20\d\d-\d\d-\d\d)", line)
            if m:
                day = m.group(1)
                continue
            m = UP_LINE.search(line)
            if not m or not day:
                continue
            side, code, tags, o, h, l_, c, nx = m.groups()
            if side == "持有":
                continue
            tag = (tags.split("/")[0] or "未说").strip()
            rec = {"up": up, "day": day, "side": side, "code": code, "tag": tag,
                   "open": _f(o), "high": _f(h), "low": _f(l_), "close": _f(c), "next": _f(nx)}
            neg = (side == "买" and rec["next"] is not None and rec["next"] < 0) or \
                  (side == "卖" and rec["next"] is not None and rec["next"] > 0)
            key = (up, side, tag)
            if not neg:
                pos[key].append(rec)
                continue
            out.append({"id": f"up:{up}:{day}:{code}:{side}", "source": f"up:{up}",
                        "kind": "buy" if side == "买" else "sell",
                        "case": {"date": day, "code": code, "side": side, "method": tag},
                        "context": {"day_open": rec["open"], "day_high": rec["high"], "day_low": rec["low"],
                                    "day_close": rec["close"], "up": up},
                        "result": {"next_close": rec["next"],
                                   "note": "买后次日收跌" if side == "买" else "卖后次日收涨(卖飞)",
                                   "tags": tags},
                        "analog": [], "lesson": ""})
    for r in out:
        key = (r["source"].split(":", 1)[1], "买" if r["kind"] == "buy" else "卖", r["case"]["method"])
        r["analog"] = [f"up:{k['up']}:{k['day']}:{k['code']}:{'买' if key[1] == '买' else '卖'}"
                       for k in pos.get(key, [])[:2]]
    return out


def _index_pct(day):
    p = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    if not p.exists():
        return None
    for line in p.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("symbol") == "sh000001" and r.get("preClose"):
            return round((float(r["close"]) / float(r["preClose"]) - 1) * 100, 2)
    return None


def _pos_bucket(x):
    if x is None:
        return "?"
    return "低<30" if x < 30 else "中30~70" if x <= 70 else "高>70"


def user_negatives():
    out, pos = [], collections.defaultdict(list)
    for f in sorted(CASE.glob("*.json")):
        code = f.stem.split("_")[0]
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for r in rows if isinstance(rows, list) else []:
            bk = r.get("盘口") or {}
            judge = bk.get("当天看买卖对不对")
            rec = {"date": r.get("日"), "time": r.get("时"), "side": r.get("方向"), "price": r.get("价"),
                   "qty": r.get("数量"), "code": code,
                   "above_vwap": bk.get("相对当时均价%"), "limit_dist": bk.get("离涨停%"),
                   "book_ratio": bk.get("五档买/卖比"), "range_pos": bk.get("在当时日内区间位置%"),
                   "vol_ratio": bk.get("前60秒量/全天3秒均量"),
                   "close_from_entry": bk.get("收盘相对成交价%"),
                   "max30": bk.get("之后30分钟最高%"), "min30": bk.get("之后30分钟最低%"),
                   "judge": judge}
            key = (rec["side"], _pos_bucket(rec["range_pos"]))
            if judge != "错":
                pos[key].append(rec)
                continue
            out.append({"id": f"user:{code}:{rec['date']}:{rec['time']}", "source": "user",
                        "kind": "buy" if rec["side"] == "买" else "sell",
                        "case": {"date": rec["date"], "time": rec["time"], "code": code,
                                 "price": rec["price"], "qty": rec["qty"]},
                        "context": {"above_vwap": rec["above_vwap"], "limit_dist": rec["limit_dist"],
                                    "book_ratio": rec["book_ratio"], "range_pos": rec["range_pos"],
                                    "vol_ratio": rec["vol_ratio"], "index_pct": _index_pct(rec["date"] or "")},
                        "result": {"close_from_entry": rec["close_from_entry"], "max30": rec["max30"],
                                   "min30": rec["min30"], "judge": judge},
                        "analog": [], "lesson": ""})
    for r in out:
        key = ("买" if r["kind"] == "buy" else "卖", _pos_bucket(r["context"]["range_pos"]))
        r["analog"] = [f"user:{k['code']}:{k['date']}:{k['time']}" for k in pos.get(key, [])[:2]]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    recs = tzzb_negatives() + up_negatives() + user_negatives()
    if a.limit:
        recs = recs[:a.limit]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_src = collections.Counter(r["source"].split(":")[0] for r in recs)
    no_analog = sum(1 for r in recs if not r["analog"])
    L = ["# 反例库统一索引（2026-11-05；零 token）", "",
         f"> 脚本 `scripts/ontology/core/neg_lib.py`；全量 `downloads/ontology/negatives.jsonl`（{len(recs)} 条）。"
         "每条带 source / context / case / analog 血缘；analog = 同情境正例 id（tzzb 同板型+箱体+连板；UP 同手法；用户同方向+同区间档）。", "",
         "## 来源", ""]
    for k, v in by_src.most_common():
        L.append(f"- {k}: {v}")
    L += ["", f"- 有 analog 反例: {len(recs) - no_analog} / {len(recs)}（{1 - no_analog / max(1, len(recs)):.0%}）", "",
          "## 读法", "",
          "- 反例只用于「降仓 / 提醒」，不直接否决；引用时按情境相似度挂 1~2 张，标来源。",
          "- tzzb 负例 = 导师真金亏钱；UP 负例 = 次日反向（买后收跌 / 卖飞）；用户负例 = 当天自评「错」。",
          "- 反例的情境字段是买入当时可见的（盘口 / 板型 / 箱体 / 市况），不是事后归因。"]
    MD.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"negatives: {len(recs)} 条 → {OUT}")
    print("  " + " / ".join(f"{k} {v}" for k, v in by_src.most_common()))
    print(f"  analog 覆盖 {1 - no_analog / max(1, len(recs)):.0%} → {MD}")


if __name__ == "__main__":
    main()
