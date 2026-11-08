# -*- coding: utf-8 -*-
"""t1_exit_signal.py — T+1 卖出建议(11/8 建; 零 token, 纯函数)

用户 11/8: T 日买入, T+1 要有 signal 告知什么时候卖、怎么卖; 转债是 T+0。
规则(按 30 日振幅动态, 见 exit_calib_20261108.md):
  止盈 = clamp(0.30×振幅, 1.5~2.5%); 止损 = clamp(0.40×振幅, 1.2~3.0%)
  开盘段(09:30-10:00): 先到止盈=卖; 先到止损=止损; 冲高后回落 >0.5×止盈=减
  上午(10:00-11:30): 二次冲高到止盈=卖; 跌破均价且未收回=减
  午后(13:00-14:00): 反抽到均价/前高=卖
  尾盘(14:30 后): 没到止盈=尾盘卖, 不留过夜
本模块只给建议, 不读文件、不推送; signals.py 的 _t1exit 调用。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "engine" / "decide"))
import kline_similarity as KS  # noqa: E402


def levels(entry, amp30):
    amp = amp30 or 0.03
    tp = max(1.5, min(2.0, 0.30 * amp * 100))
    sl = max(1.5, min(3.0, 0.40 * amp * 100))
    return round(tp, 2), round(sl, 2)


def slot(t):
    t = str(t)[:5]
    if t < "10:00":
        return "开盘段"
    if t < "11:30":
        return "上午"
    if t < "14:00":
        return "午后"
    if t < "14:57":
        return "尾盘"
    return "尾盘竞价"


def advise(t, px, entry, amp30, vw=None, day_high=None, is_cb=False,
           tp=None, sl=None, sold_tp=False, sold_sl=False):
    """→ {action, kind, price, reason, tp, sl} 或 None(不动)"""
    if is_cb or not entry or not px:
        return None   # 转债 T+0, 不走 T+1 退出
    tp = tp or levels(entry, amp30)[0]
    sl = sl or levels(entry, amp30)[1]
    chg = (px / entry - 1) * 100
    s = slot(t)
    hit_tp = chg >= tp - 1e-9
    hit_sl = chg <= -sl + 1e-9
    if hit_sl and not sold_sl:
        return {"action": "sell", "kind": "止损", "price": px, "tp": tp, "sl": sl,
                "reason": f"T+1 现价 {px:g}({chg:+.2f}% vs 买价 {entry:g}) 触及 -{sl:g}% 止损"}
    if hit_tp and not sold_tp:
        return {"action": "sell", "kind": "止盈", "price": px, "tp": tp, "sl": sl,
                "reason": f"T+1 现价 {px:g}({chg:+.2f}% vs 买价 {entry:g}) 触及 +{tp:g}% 止盈"}
    # 开盘段: 冲高后回落 > 0.5×止盈 = 减
    if s == "开盘段" and day_high and day_high >= entry * (1 + tp / 100 * 0.8):
        peak = (day_high / entry - 1) * 100
        if (day_high - px) / day_high * 100 >= tp * 0.5:
            return {"action": "sell", "kind": "冲高回落", "price": px, "tp": tp, "sl": sl,
                    "reason": f"开盘冲高到 {peak:+.2f}% 后回落 {(day_high - px) / day_high * 100:.2f}%, 先减"}
    # 上午: 跌破均价且未收回 = 减
    if s == "上午" and vw and px < vw and chg > -sl:
        return {"action": "watch", "kind": "跌破均价", "price": px, "tp": tp, "sl": sl,
                "reason": f"现价 {px:g} 跌破均价 {vw:.3f}({chg:+.2f}%), 不补; 再破 -{sl:g}% 走"}
    # 午后: 反抽到均价上方 = 卖
    if s == "午后" and vw and px >= vw and chg > 0:
        return {"action": "sell", "kind": "午后反抽", "price": px, "tp": tp, "sl": sl,
                "reason": f"午后反抽到均价 {vw:.3f} 上方({chg:+.2f}%), 反抽卖"}
    # 尾盘: 没到止盈 = 尾盘卖, 不留过夜
    if s == "尾盘" and chg > -sl and chg < tp:
        return {"action": "sell", "kind": "尾盘", "price": px, "tp": tp, "sl": sl,
                "reason": f"14:30 后仍未到 +{tp:g}%({chg:+.2f}%), 尾盘卖, 不留过夜"}
    return None
