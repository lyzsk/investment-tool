# -*- coding: utf-8 -*-
"""draw_runtime.py — 09:35 vs 09:45 真实快照对照（11/7 v2，零 token）
只画当时可见的数据快照 + build_pack 展开；不编造 09:45 的想法。
"""
import gzip
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "architecture"
EV = OUT / "evidence_20261106"
DAY, SYM, CODE = "2026-11-06", "sz002708", "002708"
PC, COST, QTY = 20.69, 17.955, 200
CONSULT = ROOT / "results/_live" / DAY / "consult/liuyiqing/8947962ca097c1ff"

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False
BG = "#15171c"; FG = "#d7dae0"; MUTE = "#8b93a1"; DIM = "#6b7280"
BLUE = "#3b82f6"; GREEN = "#22c55e"; ORANGE = "#f59e0b"; PURPLE = "#a78bfa"; RED = "#ef4444"; YELLOW = "#fbbf24"


# ---------------------------------------------------------------- data
def load_book():
    rows = []
    with gzip.open(ROOT / "downloads/market" / DAY / "book_snap.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            if SYM not in line:
                continue
            o = json.loads(line)
            if o["s"] == SYM:
                rows.append(o)
    return rows


BOOK = load_book()


def snap(at):
    o = [x for x in BOOK if x["t"] <= at][-1]
    v, a = o["v"], o["a"]
    vis = [x for x in BOOK if x["t"] <= at and x["p"] > 0]
    hi = max(vis, key=lambda x: x["p"]); lo = min(vis, key=lambda x: x["p"])
    return {"t": o["t"], "p": o["p"], "v": v, "a": a, "vwap": a / v if v else 0,
            "bid": o["b"], "ask": o["k"], "hi": hi["p"], "hi_t": hi["t"], "lo": lo["p"], "lo_t": lo["t"],
            "pct": (o["p"] / PC - 1) * 100, "pnl": (o["p"] / COST - 1) * 100}


A, B = snap("09:35:00"), snap("09:45:00")
assert (A["p"], B["p"]) == (19.97, 19.84), (A["p"], B["p"])
assert (A["vwap"].__round__(3), B["vwap"].__round__(3)) == (19.915, 19.929)


def bars_upto(at):
    """返回已完成的 1m bar；bar 时间=该分钟结束时刻（09:31 覆盖 09:30）。"""
    cut = at[:5]
    groups = {}
    for o in BOOK:
        if o["p"] <= 0 or o["t"] >= at:
            continue
        m = o["t"][:5]
        if m >= cut or m < "09:30":
            continue
        groups.setdefault(m, []).append(o)
    out = []
    for m in sorted(groups):
        pts = groups[m]
        h, mm = int(m[:2]), int(m[3:5]) + 1
        if mm == 60:
            h, mm = h + 1, 0
        out.append({"label": f"{h:02d}:{mm:02d}", "o": pts[0]["p"], "h": max(x["p"] for x in pts),
                    "l": min(x["p"] for x in pts), "c": pts[-1]["p"], "cv": pts[-1]["v"], "ca": pts[-1]["a"]})
    prev_v = prev_a = 0
    for b in out:
        b["v"] = b["cv"] - prev_v
        b["a"] = b["ca"] - prev_a
        prev_v, prev_a = b["cv"], b["ca"]
    return out


BA, BB = bars_upto("09:35:00"), bars_upto("09:45:00")
assert len(BA) == 5 and len(BB) == 15, (len(BA), len(BB))


def idx(at):
    want = {"sh000001": "上证", "sz399001": "深证", "sz399006": "创业板",
            "sh000688": "科创50", "sh000300": "沪深300", "sz399303": "国证2000"}
    rows = [json.loads(l) for l in open(ROOT / "downloads/market" / DAY / "index_snap.jsonl", encoding="utf-8")]
    out = {}
    for s, n in want.items():
        c = [r for r in rows if r["s"] == s and r["t"] <= at][-1]
        out[n] = {"t": c["t"], "p": c["p"], "pct": (c["p"] / c["pc"] - 1) * 100,
                  "h": (c["h"] / c["pc"] - 1) * 100, "l": (c["l"] / c["pc"] - 1) * 100}
    return out


IA, IB = idx("09:35:00"), idx("09:45:00")
assert abs(IA["上证"]["pct"] + 1.55) < 0.02 and abs(IB["上证"]["pct"] + 1.70) < 0.02


def moods():
    return [json.loads(l) for l in open(ROOT / "downloads/market" / DAY / "mood.jsonl", encoding="utf-8")]


MO = moods()


def mood_at(at):
    return [x for x in MO if x["t"] <= at][-1]


MA, MB = mood_at("09:35:00"), mood_at("09:45:00")
assert (MA["t"], MB["t"]) == ("09:30:45", "09:41:01")


def sigs():
    return [json.loads(l) for l in open(ROOT / "results/_live" / DAY / "signals.jsonl", encoding="utf-8")]


SG = sigs()
S1 = next(x for x in SG if x["code"] == CODE and x["sig"] == "S1")
S7 = next(x for x in SG if x["code"] == CODE and x["sig"] == "S7")
assert S1["t"] == "09:33:54" and S7["t"] == "09:40:51"


def sig_count(a, b):
    return sum(1 for x in SG if a <= x["t"] < b)


def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


PACK = load_json(CONSULT / "pack.json")
DEC = load_json(CONSULT / "slow06.json")["decision"]
DEB = load_json(CONSULT / "slow03.json")["debate"]
CAN = load_json(CONSULT / "slow04.json")["candidates"]
FACTS_A = (EV / "facts01_0935.md").read_text(encoding="utf-8")
FACTS_B = (EV / "facts01_0945.md").read_text(encoding="utf-8")
assert "19.970" in FACTS_A and "19.840" in FACTS_B
assert PACK.get("prev_decision") is None
assert "偏空防守" in DEC["stance"]
assert PACK["market_state"]["market"]["zt"] == 85.0 and PACK["market_state"]["market"]["rise"] == 4506.0
assert PACK["live02"]["mood"]["zt"] == 14 and PACK["live02"]["mood"]["rise"] == 434
assert "上涨 365" in PACK["facts01"] and "S7" not in PACK["facts01"]
assert "上涨 434" in FACTS_B
assert "20.83" in DEC["action"] and "20.96" in DEC["action"]
import os, time
for _fn in ("kline_minute_live.jsonl", "kline_minute.jsonl"):
    _mt = time.localtime(os.stat(ROOT / "downloads/market" / DAY / _fn).st_mtime)
    assert (_mt.tm_hour, _mt.tm_min) >= (15, 0), (_fn, _mt.tm_hour, _mt.tm_min)


# ---------------------------------------------------------------- drawing
def box(ax, x, y, w, h, color, title=None, fs=8.2, fill="#1b1e24"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012,rounding_size=0.06",
                                linewidth=1.1, edgecolor=color, facecolor=fill))
    if title:
        ax.text(x + 0.12, y + h - 0.10, title, ha="left", va="top", color=color, fontsize=fs, weight="bold")


def lines(ax, x, y, rows, fs=6.5, color=FG, lh=0.135):
    for i, s in enumerate(rows):
        if s.startswith("!"):
            ax.text(x, y - i * lh, s[1:], ha="left", va="top", color=RED, fontsize=fs)
        elif s.startswith("~"):
            ax.text(x, y - i * lh, s[1:], ha="left", va="top", color=MUTE, fontsize=fs)
        elif s.startswith("+"):
            ax.text(x, y - i * lh, s[1:], ha="left", va="top", color=GREEN, fontsize=fs)
        else:
            ax.text(x, y - i * lh, s, ha="left", va="top", color=color, fontsize=fs)


def fmt_money(x):
    return f"{x/1e8:.2f} 亿" if x >= 1e8 else f"{x/1e4:.0f} 万"


fig, ax = plt.subplots(figsize=(20, 26), facecolor=BG)
ax.set_facecolor(BG); ax.axis("off"); ax.set_xlim(0, 20); ax.set_ylim(0, 26)

LX, LW = 0.35, 7.35
MX, MW = 7.95, 4.05
RX, RW = 12.25, 7.35
CH = 0.135  # line height

ax.text(0.35, 25.55, "同一个 skill · 同一个市场 · 同一只票：09:35 → 09:45 到底能看到什么",
        color=FG, fontsize=18, weight="bold")
ax.text(0.35, 25.12, "11/06 刘忆青 × 光洋股份 002708｜左/右只放当时可见的数据快照（3 秒盘口 / 指数 / 情绪 / 信号）；中间只放机械能算的差；"
                     "build_pack 与 chain 另起两段", color=MUTE, fontsize=9.2)

for x, c, t in [(LX + LW / 2, BLUE, "09:35:00  当时可见（快照 A）"),
                (MX + MW / 2, RED, "Δ 15 分钟（机械计算）"),
                (RX + RW / 2, ORANGE, "09:45:00  当时可见（快照 B）")]:
    ax.text(x, 24.72, t, ha="center", color=c, fontsize=12, weight="bold")

# ---------------- ① 3s book
y, h = 23.0, 1.52
box(ax, LX, y, LW, h, BLUE, "① 个股盘口 · 3 秒（book_snap 原样）")
box(ax, MX, y, MW, h, RED, "真正变了什么")
box(ax, RX, y, RW, h, ORANGE, "① 个股盘口 · 3 秒（book_snap 原样）")

def book_lines(s):
    b, k = s["bid"], s["ask"]
    return [
        f"价 {s['p']:.2f}  {s['pct']:+.2f}%（昨收 {PC}）｜持仓 {s['pnl']:+.2f}%",
        f"均价 {s['vwap']:.3f}｜量 {s['v']/1e4:.1f} 万股 / {fmt_money(s['a'])}",
        f"日高 {s['hi']:.2f}({s['hi_t'][:5]}:{s['hi_t'][6:]})｜日低 {s['lo']:.2f}({s['lo_t'][:5]}:{s['lo_t'][6:]})",
        "买 " + "  ".join(f"{p:.2f}×{v}" for p, v in b),
        "卖 " + "  ".join(f"{p:.2f}×{v}" for p, v in k),
    ]

lines(ax, LX + 0.12, y + h - 0.34, book_lines(A), fs=6.6, lh=CH)
lines(ax, RX + 0.12, y + h - 0.34, book_lines(B), fs=6.6, lh=CH)
lines(ax, MX + 0.10, y + h - 0.34, [
    f"{B['p']-A['p']:+.2f} 元 / {B['p']/A['p']*100-100:+.2f}%",
    f"均价 {B['vwap']-A['vwap']:+.3f}｜量 +{(B['v']-A['v'])/1e4:.0f} 万股",
    f"09:40:51 冲高 {B['hi']:.2f}（S7）",
    "09:43:24 回落 19.65（-3.49%）",
    f"09:45 价 {B['p']:.2f} < 均价 {B['vwap']:.3f}",
    "→ 09:43 两条都成立；09:45 仍在均价下",
], fs=6.6, lh=CH)

# ---------------- ② minute bars
y, h = 20.85, 1.95
box(ax, LX, y, LW, h, GREEN, "② 分钟线 · 当时到底有没有？")
box(ax, MX, y, MW, h, RED, "10 根新 1m（09:36–09:45）")
box(ax, RX, y, RW, h, GREEN, "② 分钟线 · 当时到底有没有？")
barl = lambda b: f"{b['label']} {b['o']:.2f}/{b['h']:.2f}/{b['l']:.2f}/{b['c']:.2f}  {b['v']/1e4:.0f}万"
lines(ax, LX + 0.12, y + h - 0.32, [
    "~1m 文件不存在（当时只有 3 秒盘口）。但同一包里：",
    "~facts01 用 book_snap 现合成 → 表里写『1分钟线』、20.250；",
    "~levels 没走合成 → 原文『2026-11-06 没有 002708 的分钟线』。",
    "~按 3 秒盘口可合成的 5 根完整 1m（bar 时间=该分钟结束）：",
] + [barl(b) for b in BA] + [
    f"09:36 首笔 {A['p']:.2f}（进行中）",
], fs=6.1, lh=CH)
lines(ax, MX + 0.10, y + h - 0.32, [
    f"09:36–09:45 共 10 根",
    f"价格 {BA[-1]['c']:.2f} → {BB[-1]['c']:.2f}",
    f"期间高 {max(b['h'] for b in BB[5:]):.2f} / 低 {min(b['l'] for b in BB[5:]):.2f}",
    f"量 +{sum(b['v'] for b in BB[5:])/1e4:.0f} 万股",
    "~09:40 高 20.36",
    "~09:42 19.75 / 09:44 19.71",
], fs=6.6, lh=CH)
lines(ax, RX + 0.12, y + h - 0.32, [
    "~当时：1m 文件仍不存在（15:02 才由 book_snap 合成）",
    "~可合成 15 根完整（09:31–09:45）+ 09:46 首笔 19.84",
] + [barl(BB[i]) for i in (0, 1, 4, 5, 9, 10, 14)], fs=6.2, lh=CH)

# as-of warning
box(ax, LX, 20.38, RX + RW - LX, 0.40, RED, None, fill="#2a1818")
ax.text(LX + 0.12, 20.70, "注意：事后合成 ≠ 当时可见：kline_minute_live.jsonl 写于 15:02、kline_minute.jsonl 写于 15:44，source 都是 book_snap；"
                          "今天用同一 levels 查询重放 09:35/09:45 会显示『盘中分钟线』——这是回放幻觉。09:41 的真实检索明确写『没有分钟线』。",
        color="#fca5a5", fontsize=6.7, va="top")

# ---------------- ③ index
y, h = 18.75, 1.50
box(ax, LX, y, LW, h, BLUE, "③ 指数 · 3 秒（index_snap 同一时刻）")
box(ax, MX, y, MW, h, RED, "早盘修复回吐")
box(ax, RX, y, RW, h, ORANGE, "③ 指数 · 3 秒（index_snap 同一时刻）")
def idx_lines(d):
    return [f"{n} {v['p']:.2f} {v['pct']:+.2f}%  (日高 {v['h']:+.2f} / 日低 {v['l']:+.2f})"
            for n, v in d.items()]
lines(ax, LX + 0.12, y + h - 0.32, idx_lines(IA), fs=6.4, lh=CH)
lines(ax, RX + 0.12, y + h - 0.32, idx_lines(IB), fs=6.4, lh=CH)
lines(ax, MX + 0.10, y + h - 0.32, [
    f"上证 {IA['上证']['pct']:+.2f} → {IB['上证']['pct']:+.2f}",
    f"创业板 {IA['创业板']['pct']:+.2f} → {IB['创业板']['pct']:+.2f}",
    f"国证2000 {IA['国证2000']['pct']:+.2f} → {IB['国证2000']['pct']:+.2f}",
    "三大指数都从 09:35 的日高回落",
    "→ 指数在跌，情绪在修复（背离）",
], fs=6.5, lh=CH)

# ---------------- ④ mood
y, h = 16.65, 1.95
box(ax, LX, y, LW, h, BLUE, "④ 情绪 / 涨停 · 5 分钟采样（mood.jsonl）")
box(ax, MX, y, MW, h, RED, "情绪在修复")
box(ax, RX, y, RW, h, ORANGE, "④ 情绪 / 涨停 · 5 分钟采样")
def mood_lines(m):
    return [
        f"最新快照 t={m['t']}（{'09:35 时最新' if m is MA else '09:45 时最新，滞后 4 分钟'}）",
        f"涨停 {m['zt']} / 炸板 {m.get('zb')} / 跌停 {m['dt']}",
        f"涨 {m['rise']} / 跌 {m['fall']} / 平 {m.get('flat')}｜均值 {m['avg']:+.2f}%",
        f"封板率 {m.get('seal')}%｜梯队 " + " / ".join(f"{k}{v}" for k, v in (m.get("ladder") or {}).items()),
        "最高 浙文影业5板 闽发铝业5板 永臻股份4板",
    ]
lines(ax, LX + 0.12, y + h - 0.32, mood_lines(MA), fs=6.4, lh=CH)
lines(ax, RX + 0.12, y + h - 0.32, mood_lines(MB), fs=6.4, lh=CH)
lines(ax, MX + 0.10, y + h - 0.32, [
    "09:35:54 涨停11 涨365 均值-2.20",
    "09:41:01 涨停14 涨434 均值-2.19",
    "09:46:09 涨停15 涨523 均值-2.18",
    "→ 15 分钟内涨停 7→14、上涨 78→434",
    "但指数同期在回落",
], fs=6.5, lh=CH)

box(ax, LX, 16.12, RX + RW - LX, 0.44, YELLOW, None, fill="#2a2418")
ax.text(LX + 0.12, 16.47, "注意：同一个 09:41 pack 里有三套市况：02 market_state 用 11/05 收盘（涨停 85 / 上涨 4506 / 均值 +2.41）；"
                          "facts01 用 09:35 快照（涨停 11 / 上涨 365）；live02 用 09:41:01（涨停 14 / 上涨 434）。人看到一套，skill 看到三套。",
        color="#fcd34d", fontsize=6.7, va="top")

# ---------------- ⑤ signals
y, h = 14.95, 1.08
box(ax, LX, y, LW, h, BLUE, "⑤ 信号 / 事件 · signals.jsonl")
box(ax, MX, y, MW, h, RED, "15 分钟内 231 条全市场信号")
box(ax, RX, y, RW, h, ORANGE, "⑤ 信号 / 事件 · signals.jsonl")
lines(ax, LX + 0.12, y + h - 0.32, [
    f"S1 急跌后拉起 {S1['t']} @{S1['px']:.2f} ({S1['pct']:+.2f}%)",
    "5 分钟 20.26 → 19.63（-3.11%），42 秒收回 19.99、站上均价",
], fs=6.5, lh=CH)
lines(ax, MX + 0.10, y + h - 0.32, [
    "S13 买墙变卖墙 40｜S12 27｜S7 25｜S1 25｜D1 19",
    f"002708：S7 开盘冲高到位 {S7['t']} @{S7['px']:.2f}（P80=+1.98%）",
], fs=6.4, lh=CH)
lines(ax, RX + 0.12, y + h - 0.32, [
    "~截至 09:45 无更新的 S 信号",
    "S7 没进 09:41 的 pack（facts01 全文无 'S7'）",
    "→ skill 看到 20.26 的价格，没看到「冲高到位」",
], fs=6.4, lh=CH)

# ---------------- timeline
box(ax, LX, 13.55, RX + RW - LX, 1.15, YELLOW, "人看到的 15 分钟（点全部来自 3 秒盘口 / signals；09:41 是唯一一次真实决策）")
def tx(hhmmss):
    h, m, sec = int(hhmmss[:2]), int(hhmmss[3:5]), int(hhmmss[6:8])
    mins = (h * 60 + m + sec / 60) - (9 * 60 + 30)
    return 0.9 + mins / 15 * 18.4
ax.plot([tx("09:35:00"), tx("09:45:00")], [14.06, 14.06], color=BLUE, lw=5, alpha=0.10, solid_capstyle="butt")
ax.plot([0.9, 19.3], [14.06, 14.06], color="#3a3f4a", lw=1.3)
pts = [
    ("09:30:24", "19.50 日低", -1, MUTE),
    ("09:31:27", "20.26 第一波高", 1, BLUE),
    ("09:33:54", "S1 19.63→19.99", -1, GREEN),
    ("09:35:00", "19.97 均价上", 1, BLUE),
    ("09:40:51", "20.36 S7 冲高到位", 1, ORANGE),
    ("09:41:01", "20.26 偏空决策", 1, RED),
    ("09:43:24", "19.65 跌破均价", -1, RED),
    ("09:45:00", "19.84 反抽结束", 1, ORANGE),
]
for t, lab, side, c in pts:
    x = tx(t)
    ax.plot([x], [14.06], "o", color=c, ms=5.0, zorder=5)
    if t == "09:41:01":
        continue
    if t == "09:40:51":
        ax.text(x - 0.05, 14.17, "09:40:51 S7 20.36 → 09:41:01 决策 20.26", ha="center", va="bottom", color=ORANGE, fontsize=5.8)
        continue
    if t == "09:45:00":
        ax.text(19.0, 14.16, t, ha="center", va="bottom", color=c, fontsize=5.7)
        ax.text(19.0, 14.29, lab, ha="center", va="bottom", color=c, fontsize=5.8)
        continue
    if side > 0:
        ax.text(x, 14.16, t, ha="center", va="bottom", color=c, fontsize=5.7)
        ax.text(x, 14.29, lab, ha="center", va="bottom", color=c, fontsize=5.8)
    else:
        ax.text(x, 13.97, t, ha="center", va="top", color=c, fontsize=5.7)
        ax.text(x, 13.83, lab, ha="center", va="top", color=c, fontsize=5.8)

# ---------------- ⑥ build_pack
y, h = 9.55, 3.80
box(ax, LX, y, LW, h, PURPLE, "⑥ build_pack 展开（同一 builder + 当时可见的 3 秒数据重建）")
box(ax, MX, y, MW, h, RED, "字段变化")
box(ax, RX, y, RW, h, PURPLE, "⑥ build_pack 展开（09:45 重放；09:41 真实包见 ⑦）")

lines(ax, LX + 0.12, y + h - 0.34, [
    "facts01 · 脚本生成 11,201 字",
    "账户：002708 200股 成本17.955",
    "  现价 19.970 +11.22%；总资产 49,171",
    "  002805 14.300 +0.22%｜603248 17.950 -3.23%",
    "  600838 10.860 -10.38%｜603955 29.440 -7.33%",
    "反抽卡：起点=当日最低；≥2.08% 进反抽；",
    "  回落≥2.93% 或跌破均价线=反抽结束；",
    "  站上 20.69 + 放量2倍 + 新反抽高=改判",
    "  首波 P25/P50/P75 8.43/10.15/11.3 点；",
    "  用时中位45/P75 76分；二次冲高 9%",
    "指数：上证 -1.55｜国证2000 -2.49（3秒）",
    "情绪：09:30 涨停7/涨78/跌5114/均值-3.01%",
    "题材：机器人>轴承 退潮第15天 峰值35家",
    "龙虎榜：11-05 深股通净卖2.46亿/机构1163万",
    "live02：book 19.97｜mood 09:30:45｜index {}",
    "retrieval 7/7：levels 当时写『没有分钟线』；",
    "  events []；cases『导师没做过』；15,364B",
    "similar_samples 1 条：002242 10-13",
    "  SELL 10:35 @16.645（次日 18.19~18.38）",
    "decision_windows：trend_turn 候选；MA20 16.68",
    "!prev_decision：无（当天第一次）",
], fs=6.05, lh=CH)

lines(ax, MX + 0.10, y + h - 0.34, [
    "账户：19.970 → 19.840",
    "  +11.22% → +10.50%",
    "总资产：49,171 → 49,275",
    "情绪：09:30(7/78) → 09:41(14/434)",
    f"均价：{A['vwap']:.3f} → {B['vwap']:.3f}",
    "01 日内位置：62% → 40%",
    "  （09:41 实际包=99%；隐含高 20.26~20.27，",
    "    3秒实际 20.36 → 位置 88%）",
    "反抽卡：未进入 → 09:43:24 低 19.65",
    f"  (={ (19.65/20.36-1)*100:+.2f}%)，且 {B['p']:.2f} < {B['vwap']:.3f}",
    "  → 两条反抽结束条件都成立",
    "prev_decision：无 → 09:41 偏空@20.26",
    "!since_prev：无 → 0 根（文件不存在）",
    "  （3秒盘口可补算：高20.27 低19.65",
    "    收19.84 -2.07%，4 根等效）",
], fs=6.4, lh=CH)

lines(ax, RX + 0.12, y + h - 0.34, [
    "facts01 · 11,358 字",
    "账户：002708 200股 成本17.955",
    "  现价 19.840 +10.50%；总资产 49,275",
    "  002805 14.250 -0.13%｜603248 17.940 -3.28%",
    "  600838 10.850 -10.46%｜603955 29.870 -5.97%",
    "反抽卡：同上（静态，来自近11天）",
    "指数：上证 -1.70｜国证2000 -2.85",
    "情绪：09:41 涨停14/涨434/跌4739/均值-2.19%",
    "题材：机器人>轴承 退潮第15天（静态）",
    "龙虎榜：11-05 深股通净卖2.46亿（静态）",
    "live02：book 19.84｜mood 09:41:01｜index {}",
    "retrieval 7/7：levels 仍写『没有分钟线』",
    "  （当时真实跑）；events []；cases 没做过",
    "similar_samples：同一批（静态）",
    "decision_windows：按 09:45 state 重算",
    "prev_decision：09:41 偏空防守 @20.26",
    "!since_prev：0 根（kline_minute 当时不存在）",
    "  → 想比较『上次怎么想』，只有决策文本，",
    "    没有这 4 分钟的 bar 级变化",
], fs=6.05, lh=CH)

# ---------------- ⑦ chain
y, h = 7.25, 2.10
box(ax, LX, y, LW, h, BLUE, "⑦ chain 实际输出（09:35 没有调用）")
box(ax, MX, y, MW, h, RED, "09:41 唯一一次真实调用")
box(ax, RX, y, RW, h, ORANGE, "⑦ chain 实际输出（09:45 没有第二次调用）")
lines(ax, LX + 0.12, y + h - 0.32, [
    "09:35:00 没有调用",
    "· 没有 02/03/04/06",
    "· 没有决策文本",
    "· 没有 prev_decision（当天第一次）",
    "!→ 这一列不能写『想法』",
], fs=6.6, lh=CH)
lines(ax, MX + 0.10, y + h - 0.32, [
    "02：cycle 高潮；机器人>轴承；竞价抢跑；",
    "  pattern 趋势；market 用 11/05 涨停85/上涨4506",
    "03：多 6 / 空 9，verdict 空；最强空=昨炸板未封、",
    "  深股通净卖2.46亿、机器人退潮、二次冲高仅9%",
    "04 主选 002708 空：从 20.26 回落≥2.93%(19.67)",
    "  或跌破均价线(≈19.93) 确认",
    "06：偏空防守；挂 20.83/20.96 各100股；10:46 前",
    "  未成交且跌破均价线/19.67 → 剩余现价卖；14:50 清零",
    "confidence 候选（n=6~8 小样本）",
], fs=6.05, lh=CH)
lines(ax, RX + 0.12, y + h - 0.32, [
    "09:45:00 没有第二次调用",
    "· 没有 09:45 的 02/03/04/06",
    "+但 06 自己写的条件已成立：",
    f"  09:45 价 {B['p']:.2f} < 均价 {B['vwap']:.3f}",
    "+  →『跌破均价线』= 反抽结束确认",
    "~· 时点条件未到：06 写 10:46 前未成交",
    "~  才转现价卖",
    "!→ 机械判定=方向确认；想法=未生成",
], fs=6.6, lh=CH)

# ---------------- ⑧ verdict
y, h = 4.05, 3.00
box(ax, LX, y, LW, h, GREEN, "⑧ 市场变化：能")
box(ax, MX, y, MW, h, YELLOW, "⑧ build_pack：部分")
box(ax, RX, y, RW, h, RED, "⑧ 想法变化：不能凭空")
lines(ax, LX + 0.12, y + h - 0.34, [
    "09:35 → 09:45 的价格、量、均价、高低、",
    "指数、情绪、信号都有时间戳，差值可机械算。",
    "",
    "+本例还正好触发了 09:41 决策自己写的",
    "+反抽结束确认条件：09:43:24 低 19.65（距 20.36",
    "+-3.49%，>2.93%），且 09:45 19.84 < 均价 19.929",
    "+→ 回落（09:43）+ 跌破均价线（09:45）都成立。",
    "",
    "~备注：日高 20.36 出现在 09:40:51，",
    "~S7「开盘冲高到位」也在同一秒。",
], fs=6.8, lh=CH)
lines(ax, MX + 0.10, y + h - 0.34, [
    "三套市况同框：85/4506、11/365、14/434",
    "01 表 99% vs 3 秒 88%（09:41）",
    "S7 没进包；分钟线当时没有；",
    "prev_decision 当天第一次为空；",
    "since_prev 当时只能 0 根。",
    "",
    "→ 材料很多（~26,000 字/包），",
    "  但『同一个市场』还没做到同刻同源。",
], fs=6.5, lh=CH)
lines(ax, RX + 0.12, y + h - 0.34, [
    "11/6 同一 skill 只跑了 09:41 一次；",
    "09:35 / 09:45 都没有第二次调用。",
    "",
    "!上一版图里的『09:45 的想法』是编的。",
    "!since_prev 4 根是 15:02 合成分钟线后算的，",
    "!不是 09:45 当时能算的。",
    "",
    "+要让它存在：09:45（或 invalid_if 触发时）",
    "+同一 skill 真的再跑一次，写进 ledger。",
], fs=6.8, lh=CH)

# ---------------- ⑨ fixes
y, h = 2.05, 1.80
box(ax, LX, y, LW, h, MUTE, "⑨ 要补的四件事（按顺序）")
box(ax, RX, y, RW, h, MUTE, "上一版错在哪（四处）")
lines(ax, LX + 0.12, y + h - 0.32, [
    "1. 一个 as_of 市场快照：mood/index/book 同刻同源，",
    "   facts01 / live02 / 02 共用；禁止 11/05 收盘混进 09:41。",
    "2. 信号进包：S1/S7/D1… 带 t；09:40:51 的 S7 必须在 09:41 包里。",
    "3. 盘中实时合成 1m：book_snap → 1m（现在 15:02 才合成），",
    "   levels / since_prev 才能当时可用。",
    "4. 第二次真实调用：09:45 或 invalid_if 触发时同一 skill 再跑，",
    "   写 prev_decision / since_prev——这才叫『想法的变化』。",
], fs=6.5, lh=CH)
lines(ax, RX + 0.12, y + h - 0.32, [
    "① 只写字段清单，没有展开实际值；",
    "②『09:45 的想法』没有第二次调用，是编的；",
    "③ since_prev 4 根用的是收盘后合成分钟线，当时不可见；",
    "④ 02 市况的 85/4506 是 11/05 收盘，不是 09:41 实时。",
    "→ 这一版把这四处都改成：实际值 + 时间戳 + 来源。",
], fs=6.5, lh=CH)

ax.text(0.35, 0.95, "一句话：现在能证明『市场变了』；还不能证明『同一个 skill 的想法跟着变了』。后者要靠第二次真实调用，不能画出来。",
        color=GREEN, fontsize=10.2, weight="bold")
ax.text(0.35, 0.52, "证据：downloads/market/2026-11-06/{book_snap.jsonl.gz, index_snap.jsonl, mood.jsonl, kline_minute*.jsonl}；"
                    "results/_live/2026-11-06/consult/liuyiqing/8947962ca097c1ff/{pack.json, 01_facts.md, slow03/04/06.json}；"
                    "facts01 用同一 builder 在 09:35/09:45 机械重建（零 token，见 docs/research/architecture/evidence_20261106/）。",
        color=DIM, fontsize=6.4)
ax.text(0.35, 0.25, "图由 scripts/tools/draw_runtime.py 生成；关键数值有 assert（19.97/19.84、均价 19.915/19.929、mood 09:30:45/09:41:01、prev_decision=None、06=偏空防守）。",
        color=DIM, fontsize=6.0)

fig.savefig(OUT / "runtime_0935_vs_0945.png", dpi=150, facecolor=BG, bbox_inches="tight")
plt.close(fig)
print("→", OUT / "runtime_0935_vs_0945.png")
