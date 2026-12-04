# -*- coding: utf-8 -*-
"""theme_lifecycle.py — 题材生命周期 + 一日游识别（2026-11-09 晚；零 token）

用户口径（11/9 晚）：市场资金聚焦不可能平铺，注意力也不平铺；要区分真机会 vs 一日游量化行为，
只给 3~5 个值得盯的方向，不是铺 80 只票。

输入：md_analysis.parse(D) 当日题材 + md_analysis.parse(prev_D) 前一日题材 + 当日日线（换手/成交额）
输出：每个题材 {阶段, 涨停家数, 家数变化, 最高板, 平均换手, 平均成交额, 一日游分, 龙头}
阶段：新生 / 发酵 / 高潮 / 退潮 / 一日游
用法：python theme_lifecycle.py --date 2026-11-09
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import md_analysis as MA  # noqa: E402


def _prev_md_day(D):
    d = ROOT / "md" / "2026S4"
    days = sorted(p.stem for p in d.glob("20*.md") if p.stem < D)
    return days[-1] if days else None


def _board_num(s):
    """'2天2板' -> 2；'首板' -> 1；'--' -> 0"""
    if not s or s == "--":
        return 0
    m = __import__("re").search(r"(\d+)\s*板", s)
    if m:
        return int(m.group(1))
    if "首板" in s:
        return 1
    return 0


def _daily_metrics(D, codes):
    """当日换手/成交额（kline_day 没有换手率，用成交额 + volume 近似；缺则 None）"""
    f = ROOT / "downloads" / "market" / D / "kline_day.jsonl"
    out = {}
    if not f.exists():
        return out
    want = set(codes)
    for line in f.open(encoding="utf-8", errors="replace"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        c = o.get("symbol", "")[-6:]
        if c in want:
            out[c] = {"amt": o.get("amount"), "vol": o.get("volume"), "turnover": o.get("turnoverRate") or o.get("turnover_rate")}
    return out


def analyze(D):
    today = MA.parse(D)
    prevD = _prev_md_day(D)
    prev = MA.parse(prevD) if prevD else {}
    res = {}
    for t, v in today.items():
        stocks = v["个股"]
        n = len(stocks)
        if n < 2:
            continue
        boards = [_board_num(x["board"]) for x in stocks]
        max_board = max(boards) if boards else 0
        n_ge2 = sum(1 for b in boards if b >= 2)
        codes = [x["code"] for x in stocks if x["code"]]
        met = _daily_metrics(D, codes)
        amts = [m["amt"] for m in met.values() if m.get("amt")]
        avg_amt = sum(amts) / len(amts) / 1e8 if amts else None   # 亿
        # 前一日家数
        pn = len((prev.get(t) or {}).get("个股") or [])
        chg = n - pn
        # 一日游分（0~5）：首板占比高 + 无连板 + 家数少 + 平均成交额低
        first_ratio = sum(1 for b in boards if b <= 1) / n if n else 1
        score = 0
        if first_ratio >= 0.85:
            score += 2
        if n_ge2 == 0:
            score += 2
        if n <= 4:
            score += 1
        if avg_amt is not None and avg_amt < 5:
            score += 1
        one_day = score >= 4
        # 11/10 用户纠正：首日爆发不等于一日游。前一日已有高标，今日老高标断板、低位新首板扩散且家数增加，
        # 应标“高低切/扩散”候选，明日看 2 板承接；不能直接归为“不碰”。
        prev_stocks = (prev.get(t) or {}).get("个股") or []
        prev_max = max((_board_num(x.get("board")) for x in prev_stocks), default=0)
        high_low = prev_max >= 2 and max_board <= 1 and first_ratio >= 0.7 and n > pn
        if high_low:
            stage = "高低切/扩散"
            one_day = False
        if high_low:
            stage = "高低切/扩散"
        elif one_day:
            stage = "一日游"
        elif pn == 0 and n <= 4:
            stage = "新生"
        elif n > pn and n_ge2 >= 1:
            stage = "发酵"
        elif n >= pn and max_board >= 3:
            stage = "高潮"
        elif n < pn * 0.7:
            stage = "退潮"
        else:
            stage = "震荡"
        # 龙头：板高最高、涨停时间最早
        leader = max(stocks, key=lambda x: (_board_num(x["board"]), -len(x["seal_t"] or "99:99")))
        res[t] = {
            "阶段": stage, "涨停家数": n, "家数变化": chg, "最高板": max_board, "2板以上": n_ge2,
            "首板占比": round(first_ratio, 2), "平均成交额亿": round(avg_amt, 2) if avg_amt else None,
            "一日游分": score, "归因": (v.get("归因") or "")[:160],
            "龙头": {"name": leader["name"], "code": leader["code"], "board": leader["board"], "seal_t": leader["seal_t"], "logic": leader["logic"]},
            "个股": stocks,
        }
    return res


def focused(D, top=5):
    """只返回值得盯的方向：排除一日游、按阶段权重 + 家数排序"""
    r = analyze(D)
    w = {"发酵": 3, "高潮": 2, "新生": 2, "高低切/扩散": 2, "震荡": 1, "退潮": 0, "一日游": -1}
    rows = [(t, v) for t, v in r.items() if v["阶段"] != "一日游"]
    rows.sort(key=lambda kv: (-w.get(kv[1]["阶段"], 0), -kv[1]["涨停家数"]))
    return rows[:top]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    r = analyze(a.date)
    print(f"{a.date}: {len(r)} 个题材")
    for t, v in sorted(r.items(), key=lambda kv: (-kv[1]["涨停家数"],)):
        print(f"  [{v['阶段']}] {t}: {v['涨停家数']}家(变化{v['家数变化']:+d}) 最高{v['最高板']}板 2板+{v['2板以上']} 首板{v['首板占比']:.0%} 一日游分{v['一日游分']} | 龙头 {v['龙头']['name']}({v['龙头']['code']}) {v['龙头']['board']} {v['龙头']['seal_t']}")
    print("\n聚焦方向:")
    for t, v in focused(a.date):
        print(f"  {t} ({v['阶段']}) → {v['龙头']['name']}({v['龙头']['code']}) {v['龙头']['board']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
