# -*- coding: utf-8 -*-
"""把 signal_strategy_search 的最佳组合渲染成深色逐笔表格 PNG。"""
import csv
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "results/live/signal_strategy_search_20261203.json"
TRADES = ROOT / "results/live/signal_strategy_best_trades_20261203.csv"
OUT = ROOT / "results/live/signal_strategy_best_20261203.png"


def font(size, bold=False):
    p = Path(r"C:/Windows/fonts/msyhbd.ttc" if bold else r"C:/Windows/fonts/msyh.ttc")
    return ImageFont.truetype(str(p), size)


def day_map(d):
    out = {}
    for l in (ROOT / "downloads/market" / d / "kline_day.jsonl").open(encoding="utf-8"):
        r = json.loads(l)
        out[str(r.get("symbol") or "")] = r
    return out


def sym(c):
    return ("sh" if c[0] in "659" else "sz") + c


def main():
    best = json.loads(BASE.read_text(encoding="utf-8"))["best"]
    rows = list(csv.DictReader(TRADES.open(encoding="utf-8-sig")))
    days = {}
    def pc(d, c):
        if d not in days:
            days[d] = day_map(d)
        return float((days[d].get(sym(c)) or {}).get("preClose") or 0)
    headers = ["买入日", "股票", "信号", "实际档", "买入分钟", "买价(vs昨收)", "卖出时间", "卖价(vs昨收)", "净收益", "资金"]
    data = []
    for r in rows:
        bp, sp = float(r["buy_px"]), float(r["sell_px"])
        bpc = pc(r["buy_date"], r["code"])
        btxt = f"{bp:.3f} ({(bp/bpc-1)*100:+.2f}%)" if bpc else f"{bp:.3f}"
        if r["status"] == "closed":
            spc = pc(r["sell_date"], r["code"])
            stxt = f"{sp:.3f} ({(sp/spc-1)*100:+.2f}%)" if spc else f"{sp:.3f}"
        else:
            stxt = f"{sp:.3f} 待卖(按12/02收盘)"
        data.append([r["buy_date"][5:], f"{r['name']}({r['code']})", r["sig"] + ("·新" if r["new"] == "1" else "·旧"),
                     r["bucket_start"] + "~" + r["bucket_end"], r["buy_bar"], btxt, r["sell_t"], stxt,
                     f"{float(r['ret_net']):+.2f}%", f"{float(r['equity']):.0f}"])
    widths = [105, 255, 100, 135, 105, 220, 120, 240, 115, 135]
    pad = 16
    title_h, summary_h, head_h, row_h, foot_h = 70, 170, 52, 48, 110
    W = sum(widths) + pad * 2
    H = title_h + summary_h + head_h + row_h * len(data) + foot_h
    im = Image.new("RGB", (W, H), "#10151f")
    d = ImageDraw.Draw(im)
    d.text((pad, 18), "12/03 固定档买入策略 · 10/26–12/02 逐笔回放", font=font(32, True), fill="#f3f6fb")
    lines = [
        (f"规则：{best['width']}分钟网格｜{best['preferred']}档第{best['nth']}张【买入】｜{best['fallback']}顺延｜"
         + (f"T+1固定09:30–{best['fixed_sell_end']}卖出窗口" if best.get("fixed_sell_end") else "T+1窗口内-6%止损/+8%回落2%")
         + "｜全仓复利"),
        f"样本：完成 {best['n']} 笔 + 未卖 {best['open']}｜胜率 {best['win']:.1f}%｜均 {best['avg']:+.2f}%/笔｜空仓 {best['no_signal_days']} 日",
        f"总收益 {best['total_pct']:+.2f}%（{best['mult']:.3f}x）｜日均几何 {best['daily_pct']:+.2f}%｜剔除未卖 {best['closed_mult']:.3f}x（日均 {best['closed_daily_pct']:+.2f}%）",
        f"前段 n{best['early']['n']} 均 {best['early']['avg']:+.2f}%｜后段 n{best['late']['n']} 均 {best['late']['avg']:+.2f}%｜置信 20%（网格内样本，非样本外）",
    ]
    for i, line in enumerate(lines):
        d.text((pad, title_h + i * 39), line, font=font(22, i == 0), fill="#dce6f2")
    y = title_h + summary_h
    x = pad
    for h, w in zip(headers, widths):
        d.rectangle((x, y, x + w, y + head_h), fill="#1d2b3d")
        d.text((x + 6, y + 11), h, font=font(21, True), fill="#9fc5ff")
        x += w
    y += head_h
    for i, row in enumerate(data):
        x = pad
        bg = "#151e2b" if i % 2 == 0 else "#111925"
        for val, w in zip(row, widths):
            d.rectangle((x, y, x + w, y + row_h), fill=bg)
            color = "#ff7d85" if val.startswith("-") and val.endswith("%") else "#7de2ae" if val.startswith("+") and val.endswith("%") else "#e5ecf5"
            d.text((x + 6, y + 10), str(val), font=font(19), fill=color)
            x += w
        y += row_h
    foot = [
        "不自信点：11/09前旧信号grade为as-of快速补算；未完整重建历史Picker可见性；9秒送达为近似；下一分钟成交仍可能低估滑点。",
        "失效条件：市场风格改变、09:41首选档及全天顺延优势消失、T+1低开穿透止损、推送延迟或分钟数据缺失。总收益含最后一笔按12/02收盘估值。",
    ]
    for i, line in enumerate(foot):
        d.text((pad, y + 12 + i * 39), line, font=font(19), fill="#e6b86e")
    im.save(OUT)
    print("WROTE", OUT, im.size, "rows", len(rows))


if __name__ == "__main__":
    main()
