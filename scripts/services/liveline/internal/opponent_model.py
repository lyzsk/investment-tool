# -*- coding: utf-8 -*-
"""opponent_model.py — 对手盘机械行为模型(11/8 建; 零 token, 纯函数)

用户 11/8: A 股很多分时走势非常接近, 因为大量量化在学 K 线机械执行。
所以除了"同情境相似", 还要能回答: 这个形态下, 对手盘大概率在哪个价位、哪个时间做什么?
本模块只做机械位 + 触及顺序 + 行为标签, 不读文件、不 depend 业务库。
相似样本的后续分布由 kline_similarity / similar_days / window_similar 提供。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "engine" / "decide"))
import kline_similarity as KS  # noqa: E402


def mechanical_levels(entry, prev=None, up=None, dn=None, vw=None):
    """量化常用的机械位: +1/+2/+3% 止盈, -1/-2% 止损, 均价, 昨收, 涨跌停"""
    lv = []
    for x in (1, 2, 3):
        lv.append({"name": f"+{x}%", "px": round(entry * (1 + x / 100), 3), "kind": "止盈"})
    for x in (1, 2):
        lv.append({"name": f"-{x}%", "px": round(entry * (1 - x / 100), 3), "kind": "止损"})
    if vw:
        lv.append({"name": "均价", "px": round(vw, 3), "kind": "多空线"})
    if prev:
        lv.append({"name": "昨收", "px": round(prev, 3), "kind": "零轴"})
    if up:
        lv.append({"name": "涨停", "px": round(up, 3), "kind": "板"})
    if dn:
        lv.append({"name": "跌停", "px": round(dn, 3), "kind": "板"})
    return lv


def first_touch(bars, px, upward=True):
    """第一次触及价位: 向上用 high, 向下用 low; 返回 bar 索引或 None"""
    for i, b in enumerate(bars):
        if upward and b[2] >= px - 1e-9:
            return i
        if not upward and b[3] <= px + 1e-9:
            return i
    return None


def hint(bars, entry, prev=None, up=None, dn=None, vw=None):
    """→ {pattern, levels, first, order, hint}
    bars = [(t,o,h,l,c)]; entry = 买入价
    """
    if not bars or not entry:
        return None
    pat = KS.path_tags([b[4] for b in bars])
    lv = mechanical_levels(entry, prev, up, dn, vw)
    tgt2 = next(x for x in lv if x["name"] == "+2%")["px"]
    stop1 = next(x for x in lv if x["name"] == "-1%")["px"]
    i2, i1 = first_touch(bars, tgt2, True), first_touch(bars, stop1, False)
    first = {"+2%": None if i2 is None else bars[i2][0],
             "-1%": None if i1 is None else bars[i1][0]}
    if i2 is not None and i1 is not None:
        order = "先+2%" if i2 < i1 else "先-1%" if i1 < i2 else "同一分钟"
    elif i2 is not None:
        order = "只到+2%"
    elif i1 is not None:
        order = "只到-1%"
    else:
        order = "都没到"

    if pat == "冲高回落":
        text = "早盘冲高后有量化止盈盘; 若 +2% 先到, 冲高卖有效; 若 -1% 先到, 说明止盈盘被砸穿, 别接"
    elif pat == "深V":
        text = "急跌后有低吸盘/止损盘出清; 看 -1% 是否先到, 先到则等二次探底"
    elif pat == "单边上涨":
        text = "量化追涨/打板盘主导; 挂 +2% 容易成交, 但注意涨停封单排队"
    elif pat == "跳水":
        text = "止损/核按钮主导; 不接飞刀, 等企稳"
    elif pat == "横盘":
        text = "多空都不动; 等放量突破或跌破, 别提前挂单"
    else:
        text = "形态不典型; 只用机械位做止损, 不预测方向"

    return {"pattern": pat, "levels": lv, "first": first, "order": order, "hint": text}
