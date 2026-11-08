# -*- coding: utf-8 -*-
"""context_fill.py — 给导师样本补“当时情境”（2026-11-03，零 token）

只补可机械核对的：
- theme: 从 md 的 `### 题材` + 涨停分析表反查（当天该票挂在哪些题材）
- auction_bin13: 从 downloads/market/<D>/auction_live_open.json 算竞价档（有文件才补）
不补 cycle_stage / mainline_role / expected_dir（没有可靠来源就留“无数据”）。
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))


SKIP_THEMES = {"复盘持仓","龙虎榜","其他","其它","同花顺投资账本","涨停分析","竞价","收评","午评","公告","电报","盘面"}


def md_theme_map():
    """(date, code) -> set(theme)"""
    out = defaultdict(set)
    for f in sorted(ROOT.glob("md/*/20*.md")):
        day = f.name[:10]
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        theme = None
        for line in text.splitlines():
            if line.startswith("### "):
                theme = line[4:].strip()
                continue
            if not theme or not line.startswith("|"):
                continue
            if re.match(r"^\|\s*-+", line):
                continue
            codes = re.findall(r"(?<!\d)(\d{6})(?!\d)", line)
            for c in codes:
                out[(day, c)].add(theme)
    return out


def auction_bins(day):
    """(code) -> bin13, 只对当天有竞价文件的有效"""
    p = ROOT / "downloads" / "market" / day / "auction_live_open.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    try:
        import open_bins as OB
        import a_rules as AR
    except Exception:
        return {}
    out = {}
    for sym, s in (d.get("symbols") or {}).items():
        px = (s.get("fin") or {}).get("px")
        prev = s.get("prev")
        if not px or not prev:
            continue
        code = str(sym)[2:]
        try:
            out[code] = OB.bin13((px / prev - 1) * 100, OB.lim_of(code), code[:2] in ("11", "12"))
        except Exception:
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills", default="liuyiqing,zhiyingjuexin,buchitudou0,taoge,lubenyuan")
    a = ap.parse_args()
    th = md_theme_map()
    th_cnt = defaultdict(int)
    for (day_, _code), _themes in th.items():
        for _t in _themes:
            th_cnt[(day_, _t)] += 1
    stats = {}
    for sk in [x.strip() for x in a.skills.split(",") if x.strip()]:
        p = ROOT / "skills" / f"{sk}-skill" / "persona" / "samples.jsonl"
        if not p.exists():
            continue
        rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        ab_cache, before = {}, 0
        for r in rows:
            dims = r.setdefault("dimensions", {})
            cur = set(dims.get("theme") or [])
            clean = sorted(cur - SKIP_THEMES - {"ST", "ST股"})
            if clean:
                dims["theme"] = clean
                before += 1
            else:
                dims.pop("theme", None)
            day, code = r.get("date"), str(r.get("code") or "")
            lookup = code
            if code[:2] in ("11", "12"):
                try:
                    sys.path.insert(0, str(ROOT / "scripts" / "services" / "liveline" / "internal"))
                    import signals as SG
                    lookup = SG.cb_stock(code) or code
                except Exception:
                    lookup = code
            themes = sorted(set(th.get((day, code), set())) | set(th.get((day, lookup), set())))
            themes = [x for x in themes if x not in SKIP_THEMES and x not in ("ST", "ST股")]
            if themes:
                dims["theme"] = themes
                r["context_source"] = "md_theme"
            if not dims.get("auction_bin13") or dims.get("auction_bin13") == "无数据":
                if day not in ab_cache:
                    ab_cache[day] = auction_bins(day)
                if code in ab_cache[day]:
                    dims["auction_bin13"] = ab_cache[day][code]
                    r["context_source"] = (r.get("context_source") or "") + "+auction"
            # 主线位置：有题材且 md 里有当日家数 → 主线/支线（不知道就留无数据）
            if dims.get("theme") and dims.get("mainline_role") in (None, "", "无数据"):
                vals = [th_cnt.get((day, t), 0) for t in dims["theme"]]
                day_max = max((n for (dd, _t), n in th_cnt.items() if dd == day), default=0)
                if vals and day_max > 0:
                    dims["mainline_role"] = "主线" if max(vals) >= day_max else "支线"
                    r["context_source"] = (r.get("context_source") or "") + "+mainline"
        p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        after = sum(1 for r in rows if (r.get("dimensions") or {}).get("theme"))
        stats[sk] = {"n": len(rows), "theme_before": before, "theme_after": after}
        print(sk, stats[sk])
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
