# -*- coding: utf-8 -*-
"""shape_topology.py — K 线形状族 / 走势拓扑 v1（2026-11-05 TODO 20；零 token）

形状向量：近 20 根日 K 收盘 / 最后收盘 − 1，再除以 ATR14%（ATR 归一，跨票可比）。
聚类：MiniBatchKMeans，k=40；名字按族内平均 20 日涨幅 / 最大回撤 / 近 5 日涨幅机械起。
结果分布：族内 T+1 开盘缺口 / T+1 最高 / T+1 收盘 / T+3 收盘 / T+3 最高。
转移：同一只票相邻交易日的族 id → 族间转移概率 top3。
MoE 预判：2026-08-01 前训练、之后测试，取训练期 T+1 最高均值最高的 5 个族，看测试期是否跑赢全市场。
输出：results/kline/_shape/shape_topology.json
      docs/review/kline_shape_topology_20261105.md
      skills/market-skill/persona/kline_families.md（生成的族清单，供模型读）
用法：python scripts/services/kline/internal/shape_topology.py [--k 40]
"""
import argparse
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from sklearn.cluster import MiniBatchKMeans

ROOT = Path(__file__).resolve().parents[4]
HIST = ROOT / "downloads" / "market" / "history" / "kline_day"
MKT = ROOT / "downloads" / "market"
OUT = ROOT / "results" / "kline" / "_shape" / "exp20"   # 实验版：20 根收盘；正式版是 shape_lib.py 的 10 根 o/h/l/c
START = "2025-09-01"
SHAPE_START = "2026-01-01"
END = "2026-11-05"
TRAIN_END = "2026-08-01"


def keep(sym):
    code = sym[2:] if len(sym) > 2 else ""
    return code[:3] in ("600", "601", "603", "605", "688", "000", "001", "002", "003", "300", "301") \
        or code[:1] in ("8", "4") or code.startswith("920")


def load_bars():
    """{code: (dates, o,h,l,c)}；history + 每日目录（10/09 后）"""
    raw = defaultdict(list)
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
            o, h, l_, c = r.get("open"), r.get("high"), r.get("low"), r.get("close")
            if None in (o, h, l_, c):
                continue
            raw[code].append((d, float(o), float(h), float(l_), float(c)))
    for f in sorted(MKT.glob("20*/kline_day.jsonl")):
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
            o, h, l_, c = r.get("open"), r.get("high"), r.get("low"), r.get("close")
            if None in (o, h, l_, c):
                continue
            raw[sym[2:]].append((d, float(o), float(h), float(l_), float(c)))
    out = {}
    for code, rows in raw.items():
        rows.sort()
        seen, uniq = set(), []
        for x in rows:
            if x[0] not in seen:
                seen.add(x[0])
                uniq.append(x)
        if len(uniq) >= 25:
            out[code] = uniq
    return out


def atr14(h, l_, c):
    pc = np.roll(c, 1)
    pc[0] = c[0]
    tr = np.maximum(h - l_, np.maximum(np.abs(h - pc), np.abs(l_ - pc)))
    atr = np.zeros_like(tr)
    atr[13] = tr[:14].mean()
    for i in range(14, len(tr)):
        atr[i] = (atr[i - 1] * 13 + tr[i]) / 14
    return atr


def build(bars):
    vecs, feats, outs, meta = [], [], [], []
    for code, rows in bars.items():
        dates = [x[0] for x in rows]
        o = np.array([x[1] for x in rows])
        h = np.array([x[2] for x in rows])
        l_ = np.array([x[3] for x in rows])
        c = np.array([x[4] for x in rows])
        atr = atr14(h, l_, c)
        n = len(c)
        for i in range(20, n - 1):
            if dates[i] < SHAPE_START:
                continue
            base = c[i]
            vol = atr[i] / base if base else 0
            win = c[i - 19:i + 1]
            v = (win / base - 1) / max(vol, 0.006)
            r20 = win[-1] / win[0] - 1
            dd = win.min() / win.max() - 1
            r5 = win[-1] / win[-6] - 1
            # 结果：T+1 / T+3（只用后面真实存在的）
            j1 = i + 1
            j3 = min(i + 3, n - 1)
            gap = o[j1] / base - 1
            hi1 = h[j1] / base - 1
            cl1 = c[j1] / base - 1
            hi3 = h[i + 1:j3 + 1].max() / base - 1 if j3 > i else np.nan
            cl3 = c[j3] / base - 1
            vecs.append(v.astype(np.float32))
            feats.append((r20, dd, r5, vol))
            outs.append((gap, hi1, cl1, hi3, cl3))
            meta.append((code, dates[i]))
    return np.array(vecs), np.array(feats, dtype=np.float32), np.array(outs, dtype=np.float32), meta


def name_family(r20, dd, r5, vol):
    if r20 > 0.15 and r5 > 0.02:
        return "上升加速"
    if r20 > 0.12 and r5 < -0.02:
        return "上升回撤"
    if r20 > 0.05 and r5 < -0.03:
        return "上升转弱"
    if r20 < -0.15 and r5 < -0.02:
        return "下跌加速"
    if r20 < -0.12 and r5 > 0.03:
        return "深跌反抽"
    if r20 < -0.05 and r5 > 0.02:
        return "下跌企稳"
    if abs(r20) < 0.05 and vol < 0.02:
        return "窄幅箱体"
    if abs(r20) < 0.06:
        return "宽幅震荡"
    if r20 > 0:
        return "温和上行"
    return "温和下行"


def describe(xs):
    xs = sorted(float(x) for x in xs if not np.isnan(x))
    if not xs:
        return "n=0"
    q = lambda p: xs[min(len(xs) - 1, int(len(xs) * p))]
    return {"n": len(xs), "mean": round(st.mean(xs) * 100, 2), "median": round(st.median(xs) * 100, 2),
            "p10": round(q(.1) * 100, 2), "p90": round(q(.9) * 100, 2),
            "win": round(sum(x > 0 for x in xs) / len(xs), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=40)
    a = ap.parse_args()
    bars = load_bars()
    V, F, O, meta = build(bars)
    print(f"stock-days {len(V)} / stocks {len(bars)} / dims {V.shape[1]}")
    rng = np.random.default_rng(42)
    idx = rng.choice(len(V), size=min(250000, len(V)), replace=False)
    km = MiniBatchKMeans(n_clusters=a.k, batch_size=8192, n_init=3, random_state=42)
    km.fit(V[idx])
    lab = km.predict(V)
    # 族统计 + 命名
    fams = {}
    for k in range(a.k):
        m = lab == k
        if not m.any():
            continue
        r20, dd, r5, vol = F[m].mean(axis=0)
        nm = name_family(r20, dd, r5, vol)
        fams[k] = {"id": k, "name": nm, "n": int(m.sum()),
                   "r20": round(float(r20) * 100, 2), "dd": round(float(dd) * 100, 2),
                   "r5": round(float(r5) * 100, 2), "atr_pct": round(float(vol) * 100, 2),
                   "t1_gap": describe(O[m, 0]), "t1_high": describe(O[m, 1]),
                   "t1_close": describe(O[m, 2]), "t3_high": describe(O[m, 3]), "t3_close": describe(O[m, 4])}
    # 转移
    trans = defaultdict(Counter)
    by_stock = defaultdict(list)
    for (code, d), k in zip(meta, lab):
        by_stock[code].append((d, int(k)))
    for code, seq in by_stock.items():
        seq.sort()
        for (d0, k0), (d1, k1) in zip(seq, seq[1:]):
            trans[k0][k1] += 1
    for k, f in fams.items():
        c = trans.get(k) or Counter()
        tot = sum(c.values()) or 1
        f["next"] = [{"id": k2, "name": fams.get(k2, {}).get("name", str(k2)), "p": round(n / tot, 3), "n": n}
                     for k2, n in c.most_common(3)]
    # MoE 预判：训练期选族，测试期验
    train = np.array([m[1] < TRAIN_END for m in meta])
    test = ~train
    base_hi = float(np.nanmean(O[test, 1])) if test.any() else None
    ranked = []
    for k, f in fams.items():
        m = (lab == k) & train
        if m.sum() >= 200:
            ranked.append((k, float(np.nanmean(O[m, 1])), int(m.sum())))
    ranked.sort(key=lambda x: -x[1])
    top = ranked[:5]
    if top and test.any():
        m = np.isin(lab, [x[0] for x in top]) & test
        moe = {"train_end": TRAIN_END, "top_families": [{"id": k, "name": fams[k]["name"], "train_t1_high": round(v * 100, 2), "train_n": n}
                                                          for k, v, n in top],
               "test_n": int(m.sum()), "test_t1_high_mean": round(float(np.nanmean(O[m, 1])) * 100, 2),
               "test_all_mean": round(base_hi * 100, 2) if base_hi is not None else None,
               "lift_pp": round((float(np.nanmean(O[m, 1])) - base_hi) * 100, 2) if base_hi is not None else None}
    else:
        moe = {"insufficient": True}
    out = {"built": "2026-11-05", "k": a.k, "shape_days": int(len(V)), "stocks": len(bars),
           "families": sorted(fams.values(), key=lambda x: -x["n"]), "moe_test": moe}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "shape_topology.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    # 报告
    L = ["# K 线形状族 / 走势拓扑 v1（2026-11-05；零 token）", "",
         f"> 脚本 `scripts/services/kline/internal/shape_topology.py`；样本 {len(V)} 个票日（{len(bars)} 只正股，{SHAPE_START}~{END}）；"
         f"形状 = 近 20 根收盘相对最后收盘 ÷ ATR14%，k={a.k}。", "",
         "## 一、族清单（按样本量）", "",
         "| id | 族名 | n | 20日% | 回撤% | 近5日% | T+1最高(中位/胜率) | T+1收盘(中位/胜率) | T+3最高中位 | 次日最常去哪 |",
         "|---:|---|---:|---:|---:|---:|---|---|---:|---|"]
    for f in out["families"]:
        nxt = "、".join(f"{x['name']}{x['p']:.0%}" for x in f.get("next") or [])
        L.append(f"| {f['id']} | {f['name']} | {f['n']} | {f['r20']:+.1f} | {f['dd']:+.1f} | {f['r5']:+.1f} | "
                 f"{f['t1_high']['median']:+.2f}%/{f['t1_high']['win']:.0%} | {f['t1_close']['median']:+.2f}%/{f['t1_close']['win']:.0%} | "
                 f"{f['t3_high']['median']:+.2f}% | {nxt} |")
    L += ["", "## 二、MoE 预判（训练 2026-08-01 前 → 测试之后）", "",
          f"- 训练期 T+1 最高均值最高的 5 个族: " + "、".join(f"{x['name']}({x['train_t1_high']:+.2f}%, n={x['train_n']})" for x in moe.get("top_families") or []),
          f"- 测试期这些族 T+1 最高均值 **{moe.get('test_t1_high_mean')}%** vs 全市场 **{moe.get('test_all_mean')}%** → 超额 **{moe.get('lift_pp')}pp**（n={moe.get('test_n')}）",
          "", "读法：如果超额 ≤0，说明“按族选票”没有可用的样本外信息，MoE 先不做；若明显 >0，再把族特征接进 K 线预测 / 核对卡。", "",
          "## 三、怎么用（v1）", "",
          "- `./q shape <代码> <日期>`（待接）→ 当前族 + 族内 T+1/T+3 分布 + 最像的 3 个历史案例；",
          "- K 线预测右侧表加一行“形状族 + 族内结果”；核对卡优先挑“族内结果分化大”的样本；",
          "- 族名是机械起的，你可以在 `kline_families.md` 里改名 / 合并；改名前不要写进规则。", "",
          "## 不自信点", "",
          "- 形状只用收盘价，没放量能 / 上影线；族名是按均值阈值机械起的，可能过粗或重复。",
          "- 结果是全市场混合（含 ST / 次新 / 不同板），没按市况分层；MoE 测试只做了一次时间切分。",
          "- 20 根窗口对“刚上市 / 长期停牌”的票会偏；已用 ≥25 根过滤，但仍可能混入。"]
    (OUT / "shape_topology.md").write_text("\n".join(L), encoding="utf-8")
    # 知识 skill 视图
    K = ["# K 线形状族（自动生成 2026-11-05；v1，命名待用户确认）", "",
         "> 来源 `results/kline/_shape/shape_topology.json`；按族内结果看，不按名字猜。", ""]
    for f in out["families"][:40]:
        K.append(f"- **{f['name']}#{f['id']}** n={f['n']} · 20日{f['r20']:+.1f}% · T+1最高中位{f['t1_high']['median']:+.2f}%/胜率{f['t1_high']['win']:.0%} · T+3最高中位{f['t3_high']['median']:+.2f}%")
    (ROOT / "skills" / "market-skill" / "persona" / "kline_families_exp20.md").write_text("\n".join(K) + "\n", encoding="utf-8")
    print("\n".join(L[:12]))
    print(f"→ {OUT / 'shape_topology.json'}")


if __name__ == "__main__":
    main()
