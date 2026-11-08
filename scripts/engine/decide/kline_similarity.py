# -*- coding: utf-8 -*-
"""kline_similarity.py — 纯 K 线相似度(11/8 建; 零 token, 纯函数, 不做 IO)

用户 11/8 的判断: A 股很多分时走势非常接近, 因为大量量化在学 K 线机械执行。
所以相似度不只用"同情境"(龙头/跟风/板高/龙虎榜), 还要有"纯形状"这一路:
同样的分时形状 → 对手盘大概率做同样的机械动作 → 可以提前预判。

本模块只做形状/量能/振幅的距离计算; 历史数据加载、情境维度加权由调用方
(services/market/internal/similar_days.py / window_similar.py 或新的预计算脚本)负责。
高内聚低耦合: 不 import 任何业务模块, 不读文件。
"""
import math


def resample(vals, n=30):
    """线性插值到 n 点; 空/单点返回 None"""
    v = [float(x) for x in vals if x is not None]
    if len(v) < 2:
        return None
    if len(v) == n:
        return v
    out = []
    for i in range(n):
        x = i * (len(v) - 1) / (n - 1)
        lo = int(math.floor(x))
        hi = min(lo + 1, len(v) - 1)
        w = x - lo
        out.append(v[lo] * (1 - w) + v[hi] * w)
    return out


def shape_vector(prices, n=30):
    """→ (形状向量, 水平特征)
    形状 = 相对首价的百分比路径, 再除以自身标准差(只看"怎么走", 不看"涨多少");
    水平 = [首尾涨跌幅, 最大振幅, 波动率]
    """
    p = resample(prices, n)
    if not p or p[0] <= 0:
        return None, None
    rel = [(x / p[0] - 1) * 100 for x in p]
    mu = sum(rel) / len(rel)
    var = sum((x - mu) ** 2 for x in rel) / len(rel)
    sd = math.sqrt(var) or 1.0
    shape = [(x - mu) / sd for x in rel]
    level = [rel[-1], max(rel) - min(rel), sd]
    return shape, level


def distance(a, b, level_w=0.5):
    """两个 shape_vector 的距离; a/b = (shape, level); 缺一个返回 None"""
    if not a or not b or not a[0] or not b[0] or len(a[0]) != len(b[0]):
        return None
    ds = math.sqrt(sum((x - y) ** 2 for x, y in zip(a[0], b[0])) / len(a[0]))
    la, lb = a[1] or [0, 0, 1], b[1] or [0, 0, 1]
    scale = max(1.0, abs(la[2]), abs(lb[2]))
    dl = math.sqrt(sum(((x - y) / scale) ** 2 for x, y in zip(la, lb)) / len(la))
    return ds + level_w * dl


def match(target_prices, candidates, k=30, n=30, level_w=0.5):
    """target: 价格序列; candidates: [(key, prices)]
    → [(key, dist)] 按距离升序, 最多 k 个; 样本不足返回全部"""
    tv = shape_vector(target_prices, n)
    if not tv[0]:
        return []
    out = []
    for key, prices in candidates:
        d = distance(tv, shape_vector(prices, n), level_w)
        if d is not None:
            out.append((key, d))
    out.sort(key=lambda x: x[1])
    return out[:k]


def path_tags(prices, n=30):
    """把路径粗分成对手盘能理解的几类: 冲高回落 / 单边上涨 / 深V / 横盘 / 跳水 / 其他"""
    p = resample(prices, n)
    if not p or p[0] <= 0:
        return "未知"
    rel = [(x / p[0] - 1) * 100 for x in p]
    hi_i = max(range(len(rel)), key=rel.__getitem__)
    lo_i = min(range(len(rel)), key=rel.__getitem__)
    hi, lo, end = rel[hi_i], rel[lo_i], rel[-1]
    rng = hi - lo
    if rng < 1.0:
        return "横盘"
    # 先判"曾经冲高/深V", 再判当前方向: 冲高回落的末值可能接近最低, 不能先判跳水
    if hi_i < len(rel) * 0.4 and hi > 1.0 and end <= hi - 1.0:
        return "冲高回落"
    if lo_i < len(rel) * 0.4 and lo < -1.0 and end >= lo + 1.0:
        return "深V"
    if end >= hi - 0.5 and hi > 1.0:
        return "单边上涨"
    if end <= lo + 0.5 and lo < -1.0:
        return "跳水"
    return "其他"
