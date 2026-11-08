# -*- coding: utf-8 -*-
"""u_check_1105.py — market-skill U41/U42/U45/U47/U50/U52 + 转债开盘5分钟 机械复核（11/5，零 token）

口径：
  U50 T−1 普跌日低吸：按前一交易日涨跌幅分桶，看次日收益（全 A 正股；分普跌日 / 非普跌日）
  U52 有主线做主线：当日 md 涨停分析第一大题材（≥8 只且 ≥1.5× 第二名）成员，次日相对全市场超额
  U47 午后 13:00~13:10 转债冲高：转债分钟线，13:00 前收 → 13:01~13:10 最高，分布 / ≥3% 占比 / 见顶分钟
  U42 均价下方 + 均价下移：转债分钟线，10:30 / 11:00 / 13:30 满足「价<均价 且 均价 30 分钟下移 ≥0.5%」→ 到收盘收益；对照同时点全样本
  U45 封板失败次日：当日最高触涨停、收盘未封 → 次日 (最高/开盘−1)、(收盘/开盘−1)；对照当日封住的票
  转债开盘 5 分钟（鼎捷转债口径）：开盘第一分钟买入 → 5 分钟 / 当日收盘 / 前 30 分钟最高
  U41 / U48：需要 3 秒盘口逐笔，现有 3 秒盘口只有 10/28 一天 → 只做当天样本复核，不做多日统计（报告里注明）
输出：docs/research/u_check_20261105.md
用法：python scripts/tools/research/u_check_1105.py
"""
import datetime as dt
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HIST = ROOT / "downloads" / "market" / "history" / "kline_day"
CBMP = ROOT / "downloads" / "quotes" / "cb" / "minute_path"
OUT = ROOT / "docs" / "research" / "u_check_20261105.md"
START, END = "2026-01-01", "2026-11-05"


def keep(sym):
    if not (sym.startswith("sh") or sym.startswith("sz") or sym.startswith("bj")):
        return False
    code = sym[2:]
    return code[:3] in ("600", "601", "603", "605", "688", "000", "001", "002", "003", "300", "301") \
        or code[0] in ("8", "4") or code.startswith("920")


def load_daily():
    """{day: {code: (o,h,l,c,pc)}}，只 2026 年、只正股"""
    out = defaultdict(dict)
    for f in HIST.glob("*.jsonl"):
        sym = f.stem
        if not keep(sym):
            continue
        code = sym[2:]
        for line in f.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            d = str(r.get("tradeDate") or "")
            if d < START or d > END:
                continue
            o, h, l_, c, pc = r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("preClose")
            if None in (o, h, l_, c, pc) or not pc:
                continue
            out[d][code] = (float(o), float(h), float(l_), float(c), float(pc))
    # 2026-10-09 之后的每日目录（历史库只到 10/09）
    for f in sorted((ROOT / "downloads" / "market").glob("20*/kline_day.jsonl")):
        d = f.parent.name
        if d < START or d > END:
            continue
        for line in f.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            sym = str(r.get("symbol") or "")
            if not keep(sym):
                continue
            o, h, l_, c, pc = r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("preClose")
            if None in (o, h, l_, c, pc) or not pc:
                continue
            out[d][sym[2:]] = (float(o), float(h), float(l_), float(c), float(pc))
    return dict(out)


def dist(v):
    v = sorted(x for x in v if x is not None)
    if not v:
        return "n=0"
    q = lambda p: v[min(len(v) - 1, int(len(v) * p))]
    return (f"n={len(v)} 均{st.mean(v):+.2f} 中{st.median(v):+.2f} P10 {q(.1):+.2f} "
            f"P90 {q(.9):+.2f} 最差{v[0]:+.2f} 最好{v[-1]:+.2f}")


def pct(b):
    return (b[3] / b[4] - 1) * 100


def u50(days, D):
    buckets = [(-99, -5), (-5, -2), (-2, 2), (2, 5), (5, 99)]
    res = {k: defaultdict(list) for k in ("普跌日", "非普跌日")}
    market = {d: st.mean(pct(b) for b in D[d].values()) for d in D}
    for i in range(len(days) - 1):
        d0, d1 = days[i], days[i + 1]
        if d1 not in D or d0 not in D:
            continue
        kind = "普跌日" if market.get(d0, 0) <= -1.0 else "非普跌日"
        for code, b0 in D[d0].items():
            b1 = D[d1].get(code)
            if not b1:
                continue
            r0 = pct(b0)
            for lo, hi in buckets:
                if lo <= r0 < hi:
                    res[kind][(lo, hi)].append(pct(b1))
                    break
    L = ["## U50 T−1 普跌日低吸（全 A 正股）", ""]
    for kind in ("普跌日", "非普跌日"):
        L.append(f"**{kind}**（前一日全市场均涨 ≤ −1% 为普跌日）")
        for k in buckets:
            v = res[kind][k]
            if v:
                L.append(f"- 前一日 {k[0]:+g}~{k[1]:+g}%: {dist(v)} · 红盘 {sum(x > 0 for x in v) / len(v):.0%}")
        L.append("")
    return L


def md_topics(day):
    p = next((x for x in (ROOT / "md").glob(f"*/{day}.md")), None)
    if not p:
        return {}
    topics, cur, in_zt = defaultdict(list), None, False
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            in_zt = line.strip() == "## 涨停分析"
            cur = None
            continue
        if not in_zt:
            continue
        import re
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            cur = m.group(1).strip()
            continue
        m = re.search(r"<br>\s*(\d{6})", line)
        if m and cur:
            topics[cur].append(m.group(1))
    return dict(topics)


def u52(days, D):
    rows, detail = [], []
    for i in range(len(days) - 1):
        d0, d1 = days[i], days[i + 1]
        if d1 not in D:
            continue
        th = md_topics(d0)
        if not th:
            continue
        ranked = sorted(((len(v), k) for k, v in th.items() if k not in ("其他", "ST 股", "ST股")), reverse=True)
        if not ranked or ranked[0][0] < 8:
            continue
        if len(ranked) > 1 and ranked[0][0] < 1.5 * ranked[1][0]:
            continue
        n, topic = ranked[0]
        mem = [c for c in th[topic] if c in D[d0] and c in D[d1]]
        if len(mem) < 3:
            continue
        bench = st.mean(pct(b) for b in D[d1].values())
        rets = [pct(D[d1][c]) for c in mem]
        ex = [r - bench for r in rets]
        rows.append((d0, topic, n, len(mem), st.mean(rets), bench, st.mean(ex), sum(x > 0 for x in ex) / len(ex)))
        detail.append(f"- {d0} {topic}: 成员{len(mem)} 次日均{st.mean(rets):+.2f}% vs 市场{bench:+.2f}% 超额{st.mean(ex):+.2f}% 胜率{sum(x > 0 for x in ex) / len(ex):.0%}")
    L = ["## U52 有主线做主线（第一大题材 ≥8 只且 ≥1.5× 第二名）", ""]
    if rows:
        exs = [r[6] for r in rows]
        L.append(f"- 共 {len(rows)} 个「有主线」日；成员次日超额: {dist(exs)}；超额为正的日占比 {sum(x > 0 for x in exs) / len(exs):.0%}")
        L.append("- 明细（最近 8 天）:")
        L += detail[-8:]
    else:
        L.append("- 样本不足")
    L.append("")
    return L


def cb_rows(day):
    p = CBMP / f"{day}.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if len(r.get("p") or []) == 240 and len(r.get("v") or []) == 240:
            out.append(r)
    return out


def u47(days):
    rets, peaks, base = [], [], []
    for d in days:
        for r in cb_rows(d):
            p = r["p"]
            if not p[119] or p[119] <= 0:
                continue
            seg = p[120:130]
            i = max(range(len(seg)), key=lambda k: seg[k])
            rets.append((seg[i] / p[119] - 1) * 100)
            peaks.append(120 + i)
            seg0 = p[29:39]
            if p[28] > 0:
                base.append((max(seg0) / p[28] - 1) * 100)
    L = ["## U47 午后 13:00~13:10 转债冲高", "",
         f"- 13:01~13:10 最大涨幅: {dist(rets)}",
         f"- ≥3% 占比 {sum(x >= 3 for x in rets) / len(rets):.1%} / ≥5% 占比 {sum(x >= 5 for x in rets) / len(rets):.1%}",
         f"- 见顶分钟分布: " + "、".join(f"{120 + i - 120 + 1:02d}分 {sum(x == 120 + i for x in peaks) / len(peaks):.0%}" for i in range(10)),
         f"- 对照 10:00~10:10 同口径: {dist(base)} · ≥3% 占比 {sum(x >= 3 for x in base) / len(base):.1%}",
         ""]
    return L


def u42(days):
    cond, allv = [], []
    for d in days:
        for r in cb_rows(d):
            p, v = r["p"], r["v"]
            # 累计均价(成交额/成交量)；分钟 p 近似当分钟成交均价
            cum_pv, cum_v, vwap = 0.0, 0.0, []
            for x, y in zip(p, v):
                cum_pv += x * y
                cum_v += y
                vwap.append(cum_pv / cum_v if cum_v else x)
            for idx in (59, 89, 149):      # 10:30 / 11:00 / 13:30
                if idx - 30 < 0 or not p[idx]:
                    continue
                fwd = (p[-1] / p[idx] - 1) * 100
                allv.append(fwd)
                if p[idx] < vwap[idx] and vwap[idx - 30] > 0 and (vwap[idx] / vwap[idx - 30] - 1) * 100 <= -0.5:
                    cond.append(fwd)
    L = ["## U42 均价下方 + 均价 30 分钟下移 ≥0.5%（转债）", "",
         f"- 满足条件（10:30/11:00/13:30）到收盘收益: {dist(cond)} · 正收益占比 {sum(x > 0 for x in cond) / len(cond):.1%}" if cond else "- 无样本",
         f"- 同时点全样本对照: {dist(allv)} · 正收益占比 {sum(x > 0 for x in allv) / len(allv):.1%}",
         ""]
    return L


def limit_rate(code):
    return 30 if code[0] in ("8", "4") or code.startswith("920") else 20 if code.startswith(("30", "68")) else 10


def u45(days, D):
    fail_next, seal_next = [], []
    for i in range(len(days) - 1):
        d0, d1 = days[i], days[i + 1]
        for code, b in D[d0].items():
            lim = round(b[4] * (1 + limit_rate(code) / 100), 2)
            b1 = D[d1].get(code)
            if not b1:
                continue
            if b[1] >= lim - 0.005:
                if b[3] < lim - 0.005:
                    fail_next.append(((b1[1] / b1[0] - 1) * 100, (b1[3] / b1[0] - 1) * 100))
                else:
                    seal_next.append(((b1[1] / b1[0] - 1) * 100, (b1[3] / b1[0] - 1) * 100))
    L = ["## U45 封板失败次日（最高触板、收盘未封）", "",
         f"- 封板失败次日 最高/开盘−1: {dist([x[0] for x in fail_next])} · 正收益占比 {sum(x[0] > 0 for x in fail_next) / len(fail_next):.1%}",
         f"- 封板失败次日 收盘/开盘−1: {dist([x[1] for x in fail_next])} · 正收益占比 {sum(x[1] > 0 for x in fail_next) / len(fail_next):.1%}",
         f"- 对照（当日封住）次日 最高/开盘−1: {dist([x[0] for x in seal_next])}",
         ""]
    return L


def cb_open5(days):
    r5, rc, rmax = [], [], []
    for d in days:
        for r in cb_rows(d):
            p = r["p"]
            if not p[0] or p[0] <= 0:
                continue
            r5.append((p[4] / p[0] - 1) * 100)
            rc.append((p[-1] / p[0] - 1) * 100)
            rmax.append((max(p[:30]) / p[0] - 1) * 100)
    L = ["## 转债开盘 5 分钟（鼎捷转债口径的通用统计）", "",
         f"- 开盘第一分钟买入 → 5 分钟收益: {dist(r5)} · 正收益占比 {sum(x > 0 for x in r5) / len(r5):.1%}",
         f"- → 当日收盘收益: {dist(rc)} · 正收益占比 {sum(x > 0 for x in rc) / len(rc):.1%}",
         f"- → 前 30 分钟最高: {dist(rmax)}",
         ""]
    return L


def main():
    D = load_daily()
    days = sorted(D)
    md_days = [d for d in days if d >= "2026-05-28"]
    L = ["# market-skill U 项机械复核（2026-11-05；零 token）", "",
         f"> 日线样本 {days[0]} ~ {days[-1]}（{len(days)} 个交易日，正股 {len(D[days[-1]])} 只）；"
         f"转债分钟线 {md_days[0]} ~ {md_days[-1]}。只报数，不改 user_found.md 原话。", ""]
    L += u50(days, D)
    L += u52(days, D)
    L += u47(md_days)
    L += u42(md_days)
    L += u45(days, D)
    L += cb_open5(md_days)
    L += ["## U41 / U48 / U49 说明", "",
          "- U41（炸板 ≤3 分钟回封 → 转债 5 分钟跟进）：多日统计需要逐笔/3 秒盘口识别炸板回封时刻；本地 3 秒盘口只有 2026-10-28 一天（book_snap.jsonl.gz），"
          "当天样本已在 user_found.md 记录（福莱新材/福新转债），**多日统计暂无法做**。",
          "- U48（墙位翻转）：已有 10/28 全池回放结论（S12 44% / S13 56%，基准 49%，全池无优势）；子集（关键价墙）需要更多 3 秒盘口日，**暂不做**。",
          "- U49 已核销（负结果，见 user_found.md）。", ""]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L[:14]))
    print(f"... → {OUT}")


if __name__ == "__main__":
    main()
