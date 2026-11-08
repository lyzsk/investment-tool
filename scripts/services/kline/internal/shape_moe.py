# -*- coding: utf-8 -*-
"""shape_moe.py — 形状族到底有没有样本外信息量（11/5 TODO 20 的 MoE 预判；零 token）

读 results/kline/_shape/vec.parquet（shape_lib.py 产物：fam / p1c / p1h / trade_date）。
训练 2026-08-01 前 → 选族，测试之后 → 看 T+1 最高 / 收盘是否跑赢全样本。
另算族对 T+1 最高的解释力 eta²（组间方差 / 总方差）。
输出 results/kline/_shape/moe_test.json，并打印结论。
用法：python scripts/services/kline/internal/shape_moe.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "results" / "kline" / "_shape"
TRAIN_END = "2026-08-01"


def main():
    df = pd.read_parquet(OUT / "vec.parquet", columns=["fam", "trade_date", "p1c", "p1h", "typ"])
    df = df.dropna(subset=["p1c", "p1h"])
    train, test = df[df.trade_date < TRAIN_END], df[df.trade_date >= TRAIN_END]
    res = {"train_end": TRAIN_END, "n_train": int(len(train)), "n_test": int(len(test))}
    for col in ("p1h", "p1c"):
        g = train.groupby("fam")[col].agg(["mean", "count"])
        g = g[g["count"] >= 200].sort_values("mean", ascending=False)
        top = g.head(5)
        base = float(test[col].mean())
        sel = test[test.fam.isin(top.index)]
        # eta²：测试期族间方差 / 总方差
        gm = test.groupby("fam")[col].mean()
        cnt = test.groupby("fam")[col].count()
        overall = test[col].mean()
        ss_between = float((cnt * (gm - overall) ** 2).sum())
        ss_total = float(((test[col] - overall) ** 2).sum())
        res[col] = {
            "all_test_mean": round(base, 3),
            "top_families": [{"fam": int(k), "train_mean": round(float(v["mean"]), 3), "train_n": int(v["count"]),
                              "test_mean": round(float(gm.get(k, np.nan)), 3), "test_n": int(cnt.get(k, 0))} for k, v in top.iterrows()],
            "top_test_mean": round(float(sel[col].mean()), 3) if len(sel) else None,
            "lift_pp": round(float(sel[col].mean()) - base, 3) if len(sel) else None,
            "eta2": round(ss_between / ss_total, 5) if ss_total else None,
            "fam_dispersion_pp": round(float(gm.max() - gm.min()), 3) if len(gm) else None,
        }
    res["verdict"] = ("MoE 值得做" if (res["p1h"]["lift_pp"] or 0) > 0.3 or (res["p1c"]["lift_pp"] or 0) > 0.3
                      else "MoE 先不做（样本外没有稳定超额）")
    (OUT / "moe_test.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
