# -*- coding: utf-8 -*-
"""up_samples_build.py — B 站 UP 的"观点样本库"（11/2：UP 没有买卖腿，不能套交易样本库）。

从每日 md 的 UP 小节提取"操作/观点"条目：日期+原文+个股(若有)+五维+次日结果。
样本=观点/操作叙述，不是成交；方向只按原文词标，不伪造动机。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/mentor/internal/up_samples_build.py --up taoge
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "ontology" / "knowledge")]
import dimensions as DM  # noqa: E402

UP_HEAD = {"taoge": "桃哥", "qushitiange": "趋势天哥", "lubenyuan": "卢本圆"}


def day_map(day):
    f = ROOT / "downloads" / "market" / day / "kline_day.jsonl"
    out = {}
    if f.exists():
        for l in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(l)
                out[str(r.get("symbol") or "")[-6:]] = r
            except ValueError:
                pass
    return out


def next_day(day):
    ds = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if p.name > day and (p / "kline_day.jsonl").exists())
    return ds[0] if ds else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--up", default="taoge")
    a = ap.parse_args()
    name = UP_HEAD[a.up]
    samples = []
    for f in sorted(ROOT.glob("md/*/20*.md")):
        day = f.name[:10]
        if not re.match(r"20\d\d-\d\d-\d\d", day):
            continue
        try:
            t = f.read_text(encoding="utf-8")
        except OSError:
            continue
        for m in re.finditer(r"(?m)^#### [^\n]*" + re.escape(name) + r"[^\n]*\n([\s\S]*?)(?=^#### |\Z)", t):
            for line in m.group(1).splitlines():
                s = line.strip()
                if not s.startswith(("- **", "- **", "①", "②", "③", "④", "⑤")) or len(s) < 12:
                    continue
                code = next((x for x in re.findall(r"(?<!\d)(\d{6})(?!\d)", s)), None)
                side = "BUY" if re.search(r"低吸|买入|加仓|买", s) else "SELL" if re.search(r"卖出|清仓|减仓|卖", s) else "VIEW"
                dims, nxt = {}, {}
                if code:
                    try:
                        dims, _ = DM.build(day, code)
                    except Exception:
                        dims = DM.unknown()
                    nd = next_day(day)
                    nr = day_map(nd).get(code) if nd else None
                    nxt = {"date": nd, **{k: nr.get(k) for k in ("open", "high", "low", "close")}} if nr else {}
                kind = "day_view" if not code or side == "VIEW" else "spoken_stock"
                samples.append({"up": a.up, "kind": kind, "date": day, "published_day": day, "event_day": day,
                                "code": code, "side": side, "text": re.sub(r"\s+", " ", s)[:600],
                                "event_at": None, "time_precision": "unknown", "evidence_grade": "C",
                                "situation": None,
                                "dimensions": dims, "next": nxt, "outcome": {"next": nxt}, "type": "观点样本"})
    out = ROOT / "skills" / f"{a.up}-skill" / "persona" / "samples.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in samples), encoding="utf-8")
    print(f"{a.up}: 观点/口述样本 {len(samples)} 条 → {out}")
    # 11/7 用户批：画面 BS 单独分型；只有能定位真实交易窗口的才补 as-of 情境。
    try:
        import up_situation_build as US
        report, _ = US.build(a.up)
        print(f"{a.up}: 画面BS {report['bs_samples']} 条 / as-of卡 {report['asof_cards']} 条 / "
              f"证据 {report['evidence_grade']} / 时间 {report['time_precision']}")
    except Exception as e:   # noqa: BLE001
        print(f"{a.up}: 画面BS分级失败 {type(e).__name__}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
