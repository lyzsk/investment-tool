# -*- coding: utf-8 -*-
"""signal_grade.py — 每个信号的 a/b/c 分级判决(11/7 建, 零 token, 规则 v0)

口径(用户 11/7 定):
  买入型信号: a=买 / b=观察 / c=不买(持仓考虑卖)
  卖出型信号: a=卖 / b=观察 / c=不卖(忽略)
  所有信号至少三档; 阈值和权重先按已有统计定, 后续用 signal_odds 的分桶校准。
  仓位不在这里定(用户自己定); 这里只给胜率/赔率/样本/失效条件/引用规则。

输入: ev = signals.py 的事件; ctx = signal_context.build() 的情境包
输出: {grade, action, side, score, confidence, reasons, invalid_if, rule_ids, n, note}

数据来源(写在每个 spec 的 note):
  - S11: docs/review/s11_context_deep_20261107.md (562 条, in-sample)
  - S4a: docs/review/s4a_live_context_20261107.md
  - D1/D2/D3/S16/S18/S20: docs/review/signal_odds_20261105.md (同池基准 edge)
  - 一日游: docs/review/one_day_trip_t1_20261107.md (10,089 条)
  - 其余: signals.py 口径 + 现有 10/19~11/06 回放, 样本不足标 v0
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
RULE_INDEX = ROOT / "results" / "_live" / "rule_index.jsonl"
ODDS = ROOT / "results" / "_live" / "signal_odds.json"
T1DIR = ROOT / "results" / "_live"
_RULES = {"t": 0.0, "rows": []}
_ODDS = {"t": 0.0, "rows": {}, "meta": {}}
_T1 = {}
_KL = {}

# ---------------------------------------------------------------- 基础特征
def _features(ev, ctx):
    ir = ctx.get("intraday_regime") or {}
    regime = ir.get("state") or ctx.get("prev_regime")   # 11/9: 盘中实时优先, 没有回退 T-1
    market_green = None
    mn = ctx.get("market_now") or ""
    if "上证" in mn:
        try:
            market_green = float(mn.split("上证 ")[1].split("%")[0]) < 0
        except (IndexError, ValueError):
            pass
    board = ctx.get("board")
    board_bin = "首板" if board == 1 else "2~3板" if board and 2 <= board <= 3 else "≥4板" if board and board >= 4 else "无板"
    bp = ctx.get("theme_board_prev")
    board_prev_bin = "首板" if bp == 1 else "2~3板" if bp and 2 <= bp <= 3 else "≥4板" if bp and bp >= 4 else "无板"
    gap = ctx.get("gap_pct")
    gap_bin = "极低开" if gap is not None and gap <= -3 else "低开" if gap is not None and gap < -1 else \
              "平开" if gap is not None and -1 <= gap <= 1 else "高开" if gap is not None and gap <= 3 else \
              "极高开" if gap is not None else "未知"
    return {
        "board_bin": board_bin,
        "board_prev_bin": board_prev_bin,
        "slot": ctx.get("time_slot"),
        "gap_bin": gap_bin,
        "regime": regime if regime else "未知",
        "char": ctx.get("stock_char") or "未知",
        "theme": ctx.get("theme_role") or "无题材",
        "market_green": market_green,
        "hot": bool(ev.get("hot")),
        "is_cb": bool(ctx.get("is_cb")),
        "limit_pct": ctx.get("limit_pct"),
        "water_band": ctx.get("water_band"),
        "water_level": ctx.get("water_level"),
        "water_pos": ctx.get("water_pos"),
        "stock_type": ctx.get("stock_type"),
    }


def _score(spec, f):
    """按 spec.weights 累加; 返回 (score, reasons)"""
    s, reasons = 0.0, []
    for key, table in spec.get("weights", {}).items():
        v = f.get(key)
        if v is None or v not in table:
            continue
        w = table[v]
        s += w
        if w:
            reasons.append(f"{key}={v}({w:+g})")
    return s, reasons


# ---------------------------------------------------------------- 各信号 spec
# weights 的键 = _features 的字段; 值 = {特征值: 分值}
# a/c 阈值: score >= a → a; score <= c → c; 其余 b

# 11/8 逐信号回放（10 天 6335 条，grade_calib_20261108.py，T+1 可成交口径）：
#   板类 S4 系列：涨停档最好（S4b 收 +0.41% / S4a +0.01%，>8 档 -1.84%，6~8 档 -1.85%）
#   追涨类 S7/S11：2~4 档最好（S7 +1.26% / S11 +0.60%），6~8 档最差（-1.38% / -5.40%）
#   低吸类 D1/D2：水下最好（D1 -2~0 +1.23%，-8~-6 +0.74%，<-8 +0.71%；水上全负）
# 不能共用一张表：同一档位在板类/追涨类/低吸类方向相反。
_WATER_BOARD = {"涨停": 1, ">8": 0, "6~8": -1, "4~6": -1, "2~4": -1, "0~2": -1,
                "平": -1, "−2~0": -1, "−4~−2": -1, "−6~−4": -1, "−8~−6": -1, "<−8": -1, "跌停": -1}
# 追涨类 S1/S7/S11 档位权重（11/8 T+1 最高口径重算，收盘不再作主指标）：
#   三者平均最高中位：2~4 +3.80 > -4~-2 +3.17 > >8 +2.76 > 0~2 +2.40 > 6~8 +2.02 >
#   涨停 +1.77 > -6~-4 +1.56 > -2~0 +1.35 > 平 +1.00 > 4~6 +0.41（最差）
#   开盘口径分歧：S11 涨停最好(-0.40%)、S1 -2~0 最好(-1.81%)、S7 2~4 最好(-1.23%)
_WATER_CHASE = {"涨停": 0, ">8": 0.5, "6~8": 0, "4~6": -1, "2~4": 1, "0~2": 0.5,
                "平": 0, "−2~0": 0, "−4~−2": 0.5, "−6~−4": 0, "−8~−6": 0, "<−8": 0, "跌停": 0}
# S2 回踩均价：涨停档独一档强（n=11，开盘 +1.69%/最高 +9.92%/高胜 81.8%），其他档差别小
_WATER_S2 = {"涨停": 2, ">8": -0.5, "6~8": 0, "4~6": -0.5, "2~4": 0, "0~2": 0,
             "平": 0, "−2~0": 0, "−4~−2": 0.5, "−6~−4": 0, "−8~−6": -0.5, "<−8": 0, "跌停": 0}
# S8 蓄势：6~8 档最好（高 +3.10%/高胜 77.3%），4~6 档最差（高 +1.20%）
_WATER_S8 = {"涨停": 0, ">8": 0.5, "6~8": 1, "4~6": -1, "2~4": 0, "0~2": 0.5,
             "平": 0, "−2~0": 0, "−4~−2": 0, "−6~−4": 0, "−8~−6": 0, "<−8": 0, "跌停": 0}
_WATER_DIP = {"涨停": -1, ">8": -1, "6~8": -1, "4~6": -1, "2~4": -1, "0~2": 0,
              "平": 0, "−2~0": 1, "−4~−2": 0.5, "−6~−4": 0, "−8~−6": 1, "<−8": 1, "跌停": 0}
# 11/8 票型分层（1580 条买入信号，T+1 最高口径）：
#   短线炒作/高波动 +3.74%/高胜 73%/+2%率 61% > 下降趋势 +2.22%/71.3%/51.8%
#   ≈ 上升趋势 +3.74%/66.7%/54.2% > 箱体震荡 +1.49%/63.6%/41.4%（最差）
_TYPE_W = {"短线炒作/高波动": 0.5, "下降趋势": 0, "上升趋势": 0, "箱体震荡": -1, "未知": 0}

SPEC = {
    # ---- 拉升/趋势类 ----
    "S11": {
        "dir": "buy", "a": 5, "c": -2, "c_hold": "sell",   # 11/8 用户拍板: S11c 对持仓=全卖
        "weights": {
            "board_prev_bin": {"首板": 2, "2~3板": -1, "≥4板": -2, "无板": 0},
            "slot": {"早盘": 1, "上午": 0, "午后": 0.5, "尾盘": -1, "竞价": 0},
            "gap_bin": {"平开": 1, "低开": 0, "高开": 0, "极低开": -1, "极高开": -1, "未知": 0},
            "regime": {"冰点": 2, "分化": 1, "普跌": 0, "普涨": -2, "未知": 0},
            "char": {"妖/活跃": 1, "普通": 0, "炸板多": -2, "未知": 0},
            "theme": {"无题材": 1, "支线": -0.5, "主线": -1},
            "water_band": _WATER_CHASE,
            "stock_type": _TYPE_W,
        },
        "invalid": ["跌破买价 -1%", "T+1 开盘低开 >2% 且 30 分钟不收回"],
        "note": "S11 562 条 in-sample: 首板 72%/41%, 早盘 68%/39%, 冰点 73%/45%, 普涨 59%/31%, 炸板多 52%/23%, 主线 51%/26%; S11a 109 条 83%/63% 为样本内",
    },
    "S1": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"slot": {"早盘": 1, "上午": 0, "午后": 0, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普跌": -0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "普通": 0, "炸板多": -2},
                    "market_green": {True: -1, False: 0.5},
                    "water_band": _WATER_CHASE},
        "invalid": ["跌破急跌低点", "收回后 3 分钟又跌回均价下方"],
        "note": "v0: 急跌后拉起在跌市里容易接飞刀; 早盘 + 冰点/分化优先",
    },
    "S2": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"board_bin": {"首板": 1, "2~3板": 0, "≥4板": -2, "无板": 0},
                    "slot": {"早盘": 1, "上午": 0, "午后": 0, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -0.5},
                    "water_band": _WATER_S2,
                    "stock_type": _TYPE_W},
        "invalid": ["再次跌破均价线", "尾盘跌破当日均价"],
        "note": "v0: 回踩均价不破是低吸型, 高位板不适用",
    },
    "S3": {
        "dir": "buy", "a": 2, "c": -1, "a_hold": "hold", "c_hold": "sell", "c_hold_board": ("2~3板", "≥4板"),   # 11/8 逐笔: 弱买点不加仓; 只有二板以上持仓遇 S3 才卖; 首板/无板持有更好
        "weights": {"board_bin": {"首板": 1, "2~3板": 0, "≥4板": -2},
                    "board_prev_bin": {"无板": 0, "首板": 0, "2~3板": -2, "≥4板": -2},   # bd=2 高胜 33% vs 首板 71%
                    "slot": {"早盘": 1, "上午": 0.5, "午后": 0, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "普通": 0, "炸板多": -1},   # 妖 79% vs 普通 58%
                    "water_band": _WATER_CHASE},
        "invalid": ["跌破第一波高点 -1%", "二次冲高量 < 第一波 50%"],
        "note": "v0: 二次冲高看量能; 尾盘冲高多为出货",
    },
    "S7": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"board_bin": {"首板": 1, "2~3板": 0, "≥4板": -2},
                    "gap_bin": {"平开": 1, "低开": 0.5, "高开": 0, "极高开": -2, "极低开": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "water_band": _WATER_CHASE,
                    "stock_type": _TYPE_W},
        "invalid": ["冲高后回落跌破开盘价", "10:00 前回落 >3%"],
        "note": "v0: 开盘冲高到位=当天第一波, 高开过多是兑现不是启动",
    },
    "S8": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"board_bin": {"首板": 2, "2~3板": 0, "≥4板": -2},
                    "slot": {"早盘": 1, "上午": 1, "午后": 0.5, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -1},
                    "water_band": _WATER_S8,
                    "stock_type": _TYPE_W},
        "invalid": ["跌破横盘区下沿", "封板前放量跌破均价"],
        "note": "v0: 蓄势=离涨停近+横盘+均价上, 高位板蓄势容易炸",
    },
    "S9": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"board_bin": {"首板": 2, "2~3板": 0, "≥4板": -2},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -1}},
        "invalid": ["午后开盘 15 分钟没冲板", "跌破午前低点"],
        "note": "v0: 午后冲板候选=预测不是事实, 默认观察; 仅在首板+冰点/分化给 a",
    },
    "S10": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"hot": {True: 2, False: 0},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "slot": {"早盘": 1, "上午": 0.5, "午后": 0, "尾盘": -1},
                    "char": {"妖/活跃": 1, "炸板多": -1}},
        "invalid": ["再次翻绿", "拉起后 5 分钟跌回昨收下方"],
        "note": "v0: 绿翻红要放量才有效(ev.hot); 普涨日翻红不稀缺",
    },
    "S12": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "slot": {"早盘": 1, "上午": 0.5, "午后": 0, "尾盘": -1}},
        "invalid": ["再次跌破墙价", "买墙消失"],
        "note": "v0: 卖墙变买墙=转强, 但需要后续买盘确认",
    },
    "S14": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -1}},
        "invalid": ["再次跌破昨收", "企稳后 10 分钟没拉起"],
        "note": "v0: 水下翻水上企稳, 弱市里容易反复",
    },
    "S17": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "market_green": {True: 0.5, False: 1}},
        "invalid": ["09:30 后跌破竞价低点", "开盘 15 分钟不翻红"],
        "note": "v0: 竞价低吸, 低开是安全垫; 但低开低走要止损",
    },
    "S19": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"board_bin": {"首板": 1, "2~3板": 0, "≥4板": -2},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1}},
        "invalid": ["60 秒内没触板", "冲板带内回落 >2%"],
        "note": "v0: 首次冲板候选=预测不是事实, 不给 a(阈值 99), 只 b/c",
    },

    # ---- 炸板/回封 ----
    "S4a_hold": {
        "dir": "sell", "a": 3, "c": -1,
        "weights": {"board_bin": {"首板": -1, "2~3板": 1, "≥4板": 2},   # 11/8: 板高2-3 收盘 -4.3%/-5.9%, 从 0 提到 1
                    "slot": {"早盘": -1, "上午": 0, "午后": 0, "尾盘": 1},
                    "regime": {"冰点": -1, "分化": -0.5, "普涨": 1},
                    "char": {"妖/活跃": -1, "炸板多": 2},
                    "theme": {"无题材": -0.5, "支线": 0, "主线": 0.5},
                    "stock_type": {"箱体震荡": 1, "短线炒作/高波动": -0.5, "下降趋势": 0, "上升趋势": 0, "未知": 0}},   # 11/8: 箱体炸板最高仅 +0.80%, 短线 +4.43%
        "invalid": ["10 分钟内回封", "跌回均价下方"],
        "note": "持仓视角: 炸板后高位板/尾盘/普涨/炸板多 → a 卖; 首板/早盘/冰点/妖 → c 不卖(持有); 11/8 重放: 首板+早盘+冰点组次日收 +2.84%, 高位板组 -1.56%",
    },
    "S4a_dip": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"board_bin": {"首板": 1, "2~3板": -1, "≥4板": -2},
                    "slot": {"早盘": 1, "上午": 0, "午后": 0, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -2},
                    "theme": {"无题材": 0.5, "支线": 0, "主线": -0.5}},
        "invalid": ["10 分钟内回封", "跌回均价下方"],
        "note": "空仓视角: 炸板回踩低吸; 首板+早盘+冰点/分化+妖 → a 买; 高位板/普涨/炸板多 → c 不买; 11/8 重放 a 组次日收 +2.84%",
    },
    "S4b": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"board_bin": {"首板": 2, "2~3板": 0, "≥4板": -2},
                    "slot": {"早盘": 1, "上午": 0.5, "午后": 0, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -1},
                    "water_band": _WATER_BOARD,
                    "stock_type": _TYPE_W},
        "invalid": ["回封后再次开板", "封单降到回封时的一半以下"],
        "note": "v0: 回封动作; 首板+早盘+冰点/分化优先, 高位板回封溢价低",
    },
    "S6": {
        "dir": "buy", "a": 1, "c": -1,
        "weights": {"market_green": {True: -1, False: 1},
                    "gap_bin": {"平开": 0.5, "高开": 1, "极高开": 2, "低开": 0, "极低开": 0},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": 0}},
        "invalid": ["09:30 后回落跌破竞价基准", "未匹配买单被撤"],
        "note": "S6: 竞价抢筹; 高开=抢筹确认(11/6 阳光照明 09:23 高开 4.3% 后涨停, 旧权重把极高开当利空判 c, 已修)",
    },
    "S4c": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"board_bin": {"首板": 2, "2~3板": 0, "≥4板": -2},
                    "slot": {"早盘": 1, "上午": 0.5, "午后": 0, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "water_band": _WATER_BOARD},
        "invalid": ["冲板后 3 分钟没封", "涨停价卖单变大"],
        "note": "v0: 冲击涨停=过程不是结果, 默认观察; 首板+早盘+冰点/分化才 a",
    },
    "S4p": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"board_bin": {"首板": 2, "2~3板": 0, "≥4板": -2},
                    "slot": {"早盘": 1, "上午": 0.5, "午后": 0, "尾盘": -1},
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "water_band": _WATER_BOARD},
        "invalid": ["拉回后 5 分钟没回封", "再次跌破开板低点"],
        "note": "v0: 拉回贴近涨停=回封前兆, 但没回封就是诱多",
    },

    # ---- 卖出/风险类 ----
    "S5": {
        "dir": "sell", "a": 2, "c": -1,
        "weights": {"is_cb": {True: 1, False: -1},
                    "regime": {"冰点": 0.5, "分化": 0, "普涨": -1, "普跌": 0.5},
                    "char": {"妖/活跃": 1, "炸板多": -1}},
        "invalid": ["尾盘拉升后 10 分钟回落 >1.5%", "次日低开 >2%"],
        "note": "S5: 股票尾盘拉升过夜差(全市场次日 -1.24%~-1.57%); 转债 T+0 可当天了结",
    },
    "S13": {
        "dir": "sell", "a": 2, "c": -1,
        "weights": {"regime": {"普涨": 1, "分化": 0, "冰点": -1},
                    "slot": {"尾盘": 1, "午后": 0.5, "早盘": 0, "上午": 0}},
        "invalid": ["买墙重新变厚", "价格重新站上墙价"],
        "note": "v0: 买墙变卖墙=转弱, 持仓减; 冰点里可能是洗盘",
    },
    "S15": {
        "dir": "sell", "a": 2, "c": -1,
        "weights": {"regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"炸板多": 1, "妖/活跃": 0}},
        "invalid": ["重新站上昨收", "10 分钟内拉回水上"],
        "note": "v0: 水上翻水下企稳=走弱, 持仓减",
    },
    "S16": {
        "dir": "sell", "a": 2, "c": -1,
        "weights": {"market_green": {True: 0, False: 2},
                    "regime": {"普涨": 1, "分化": 0, "冰点": -1}},
        "invalid": ["09:30 后快速拉回竞价基准", "未匹配卖单被吃掉"],
        "note": "S16 106 条: 绝对 83% 主要是 beta; 上证红 +16.2pt, 绿 +0.5pt(无优势)",
    },
    "S18": {
        "dir": "sell", "a": 1, "c": -1,
        "weights": {"market_green": {True: 1, False: 1},
                    "regime": {"普涨": 1, "分化": 0.5, "冰点": 0}},
        "invalid": ["09:30 后继续冲高", "高开缺口被回补"],
        "note": "S18 41 条: 全部分组 8~10pt 正超额, 红绿都有效",
    },
    "S20": {
        "dir": "sell", "a": 2, "c": -1,
        "weights": {"market_green": {True: 1, False: 0},
                    "regime": {"普跌": 1, "冰点": 0.5, "普涨": -1}},
        "invalid": ["跌停价封单被吃掉", "快速拉回 -5% 以上"],
        "note": "S20 43 条: 风险信号; 绿市 +8.1pt, 红市样本少",
    },

    # ---- 低吸类 ----
    "D1": {
        "dir": "buy", "a": 1, "c": -1,
        "weights": {"market_green": {True: -1, False: 1},
                    "regime": {"普涨": 0, "分化": 0, "冰点": -1},
                    "water_band": _WATER_DIP},
        "invalid": ["再创新低", "跌破当日低点"],
        "note": "D1 143/1151 条: 跌市负超额(-4~-9pt), 默认不给 a(阈值 99); 红市才 b",
    },
    "D2": {
        "dir": "buy", "a": 1.5, "c": -1,
        "weights": {"market_green": {True: 1, False: 1},
                    "regime": {"冰点": 0.5, "分化": 0.5, "普涨": 0},
                    "water_band": _WATER_DIP},
        "invalid": ["跌破开盘价 -0.5%", "30 分钟不收回开盘价"],
        "note": "D2 105 条: 唯一稳定正超额 +8.2pt, 绿市 +6.4pt",
    },
    "D3": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"is_cb": {True: -2, False: 1},
                    "market_green": {True: -1, False: 1}},
        "invalid": ["再创新低", "跌破振幅位"],
        "note": "D3 134/750 条: 转债跌市最差 -19.8pt; 正股红市 +9.9pt; 转债默认 c",
    },
    "D4": {
        "dir": "buy", "a": 3, "c": -1,
        "weights": {"regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -1}},
        "invalid": ["跌停价重新封死", "封单再次变大"],
        "note": "v0: 封单松动只是观察, 不等于撬板成功",
    },
    "D5": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -1}},
        "invalid": ["再次封死跌停", "拉不回水上"],
        "note": "v0: 跌停撬板; 用户 10/28: 拉到水上=次日有卖点, 拉不上水=卖点不保证",
    },
    "S21": {
        "dir": "buy", "a": 1.5, "c": -1,
        "weights": {"water_band": _WATER_DIP,
                    "regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "char": {"妖/活跃": 1, "炸板多": -0.5}},
        "invalid": ["跌破当日低点 -1%", "尾盘没收回到水下第 3 档以上"],
        "note": "v0 断板深水: 前一日涨停+今开水下+盘中破水下第4档; 10 天 6335 条回放, 二板后未封板 -8~-6 档 T+1 收盘 +2.18%/win 85%(n=20 只作线索)",
    },
    "R1": {
        "dir": "buy", "a": 2, "c": -1,
        "weights": {"regime": {"冰点": 1, "分化": 0.5, "普涨": -1},
                    "market_green": {True: 1, False: 0}},
        "invalid": ["指数再创新低", "共振低点被跌破"],
        "note": "R1: 指数共振低点, 低吸型; 冰点/分化更可靠",
    },
    "W1": {
        "dir": "buy", "a": 99, "c": -1, "weights": {},
        "invalid": ["窗口内没有可执行价格"],
        "note": "W1 决策窗口, 只观察",
    },
    "T1": {
        "dir": "sell", "a": -999, "c": -999, "weights": {},
        "invalid": ["尾盘没卖, 次日低开 >2%"],
        "note": "T+1 卖出建议; 按 30 日振幅止盈止损(exit_calib_20261108)",
    },
}


def _default(ev, ctx):
    return {
        "grade": "b", "action": "watch", "side": "none", "score": 0.0,
        "confidence": 0.3, "reasons": ["未注册信号, 默认观察"],
        "invalid_if": ["缺少该信号的分级规则"], "rule_ids": [], "n": None,
        "note": "signal_grade v0 未覆盖",
    }


def _prob(ev, ctx):
    """L2: signal_odds 的 T+1 胜率/同池超额; 市况分组样本 ≥20 才覆盖整体"""
    if time.time() - _ODDS["t"] > 600 or not _ODDS["rows"]:
        try:
            j = json.loads(ODDS.read_text(encoding="utf-8"))
            _ODDS.update(t=time.time(), rows=j.get("rows") or {}, meta={"tgt": j.get("tgt"), "days": j.get("days")})
        except (OSError, ValueError):
            _ODDS.update(t=time.time(), rows={}, meta={})
    sig = ev.get("sig") or ""
    base = f"{sig}|{'cb' if ctx.get('is_cb') else 'stock'}"
    z = _ODDS["rows"].get(base)
    mg = ctx.get("market_green")
    if mg is not None:
        z2 = _ODDS["rows"].get(f"{base}|{'dn' if mg else 'up'}")
        if z2 and int(z2.get("n") or 0) >= 20:
            z = z2
    if not z:
        return None
    tgt = (_ODDS["meta"].get("tgt") or 3)
    return {"win1": z.get("win1"), "edge1": z.get("edge1"), "n": z.get("n"), "tgt": tgt,
            "median": z.get("median"), "p10": z.get("p10"), "p90": z.get("p90")}


def _t1(ev):
    """L2: t1_exit_<sig>.json 的开盘段/条件单统计; 没有= None"""
    sig = ev.get("sig") or ""
    if sig not in _T1:
        p = T1DIR / f"t1_exit_{sig}.json"
        try:
            _T1[sig] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, ValueError):
            _T1[sig] = None
    j = _T1[sig]
    if not j:
        return None
    tr = j.get("trigger") or {}
    return {"open5_high_median": (j.get("open5_high") or {}).get("中位"),
            "open30_high_median": (j.get("open30_high") or {}).get("中位"),
            "day_high_median": (j.get("day_high") or {}).get("中位"),
            "open_period_high_median": (j.get("open_period_high") or {}).get("中位"),
            "am_high_median": (j.get("am_high") or {}).get("中位"),
            "pm_high_median": (j.get("pm_high") or {}).get("中位"),
            "tail_high_median": (j.get("tail_high") or {}).get("中位"),
            "day_high_segment": j.get("day_high_segment"),
            "open_period_2pct": j.get("open_period_+2%"),
            "trigger_2pct": (tr.get("+2%") or {}).get("rate"),
            "trigger_2pct_min": (tr.get("+2%") or {}).get("median_min"),
            "stop_1pct": (tr.get("-1%") or {}).get("rate"),
            "behavior": j.get("behavior"),
            "order": j.get("order"),
            "by_limit": j.get("by_limit"),
            "dynamic_tp20": j.get("dynamic_tp20"),
            "dynamic_sl10": j.get("dynamic_sl10"),
            "n": j.get("n")}


def _kline_score(kl):
    """K 线相似度加分（11/8 用户令: 很有用, 先接打分；11/13 加中档）
    kl = build_kline_similar 的单票结果；样本 >=20 才用，避免小样本噪声。
    强: 次日最高中位 >=2% 且 >0 比例 >=70% → +1；中: 中位 >=1% 且 >0 >=65% → +0.5；
    负: 中位 <0 → -0.5；强负: 中位 <-1% 且 >0 <40% → -1。
    只作加分项，不改变信号本身的三档结构；档位未做样本外校准。
    """
    if not kl or int(kl.get("样本") or 0) < 20:
        return 0.0, None
    hi = kl.get("之后最高") or {}
    med, pos = hi.get("中位"), hi.get(">0比例")
    if med is None or pos is None:
        return 0.0, None
    if med >= 2.0 and pos >= 0.7:
        return 1.0, f"kline=相似次日最高中位{med:+.1f}%,>0比例{pos:.0%}(+1)"
    if med >= 1.0 and pos >= 0.65:
        return 0.5, f"kline=相似次日最高中位{med:+.1f}%,>0比例{pos:.0%}(+0.5)"
    if med < -1.0 and pos < 0.4:
        return -1.0, f"kline=相似次日最高中位{med:+.1f}%,>0比例{pos:.0%}(-1)"
    if med < 0:
        return -0.5, f"kline=相似次日最高中位{med:+.1f}%(-0.5)"
    return 0.0, None


def _kline(ev, ctx):
    """L2: 同票相似 K 线(盘后 build_kline_similar.py 预计算, 盘中查表); 没有= None"""
    D, t = ctx.get("D"), str(ctx.get("t") or "")
    if not D or not t:
        return None
    at = "10:00" if t < "10:30" else "10:30" if t < "11:30" else "11:30" if t < "14:00" else "14:00"
    key = (D, at)
    p = T1DIR / f"kline_similar_{D}_{at.replace(':', '')}.json"
    # 文件可能在本进程启动后才生成；None 不能永久缓存
    if key not in _KL or (_KL[key] is None and p.exists()):
        try:
            _KL[key] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, ValueError):
            _KL[key] = None
    j = _KL[key]
    return ((j or {}).get("codes") or {}).get(str(ev.get("code")))


def _exit_plan(ctx):
    """条件单的止盈/止损(用户 11/8: 固定 2% 对 20cm 容易卖飞, 水下固定 -1% 容易接飞刀)
    v0 按本票 30 日振幅: 止盈 0.35×振幅(clamp 1.5~3.5%), 止损 0.18×振幅(clamp 0.8~2.0%);
    同时给按涨跌幅上限比例的版本作对照(10cm +2%/-1%, 20cm +4%/-2%)。
    依据: 20cm 固定 +2% 触发 53%, +4% 只有 47% —— 按上限比例放大反而更难触发。
    """
    lim = ctx.get("limit_pct") or (20 if ctx.get("is_cb") else 10)
    amp = ctx.get("amp30") or 0.03
    # 校准(exit_calib.py, lim×振幅交叉): tp1.5/sl2.0 在各档最优; 20cm 不需要放大到 +4%
    tp = round(max(1.5, min(2.0, 0.30 * amp * 100)), 2)
    sl = round(max(1.5, min(3.0, 0.40 * amp * 100)), 2)
    return {"take_profit_pct": tp, "stop_loss_pct": sl,
            "basis": f"amp30={amp * 100:.1f}% → 0.30×={tp:.2f}%, 0.40×={sl:.2f}%",
            "by_limit": {"take_profit_pct": round(lim * 0.2, 2), "stop_loss_pct": round(lim * 0.1, 2)},
            "note": "v0 按 30 日振幅 + 分钟回测校准; 样本外复核前只作执行参考"}


def _order_plan(ev, ctx, action, exit_plan):
    """11/8: signal → 人能看懂的条件单/限价单; 价格双写(绝对值 + 相对昨收)由推送层补"""
    px = ev.get("px")
    if not px:
        return None
    tp, sl = exit_plan["take_profit_pct"], exit_plan["stop_loss_pct"]
    up = round(px * (1 + tp / 100), 3)
    dn = round(px * (1 - sl / 100), 3)
    if action == "buy":
        return {"kind": "二选一",
                "limit": {"px": px, "note": "挂现价/回踩价限价买入"},
                "conditional": {"trigger": px, "note": "突破触发买入"},
                "take": up, "stop": dn,
                "steps": [f"限价单：{px:g} 附近挂买；或条件单：突破 {px:g} 触发",
                          f"止盈 {up:g}（+{tp:g}%）；止损 {dn:g}（−{sl:g}%）",
                          "开盘 30 分钟没到止盈就按开盘段最高价下调"]}
    if action == "sell":
        return {"kind": "条件单", "take": up, "stop": dn,
                "steps": [f"止盈 {up:g}（+{tp:g}%）；止损 {dn:g}（−{sl:g}%）",
                          "开盘段先挂；10:00 未触发按回踩复核；尾盘不留"]}
    return None


def _rules_for(ev, ctx):
    """从 rule_index.jsonl 里找与本信号/情境相关的规则(只读, 可选)"""
    rules = []
    if time.time() - _RULES["t"] > 600 or not _RULES["rows"]:
        rows = []
        try:
            if RULE_INDEX.exists():
                for line in RULE_INDEX.read_text(encoding="utf-8").splitlines():
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            rows = []
        _RULES.update(t=time.time(), rows=rows)
    for r in _RULES["rows"]:
        if r.get("status") != "✅":
            continue
        text = f"{r.get('title', '')} {r.get('situation', '')} {r.get('action', '')}"
        # 只保留状态 ✅ 的规则; 情境词命中才引用
        hits = [w for w in ("涨停", "炸板", "低吸", "竞价", "尾盘", "连板", "跌停", "断板", "反核", "溢价")
                if w in text and (w in (ev.get("detail") or "") or w in (ev.get("sig_name") or "") or w in (ctx.get("theme_role") or ""))]
        if hits:
            rules.append({"rule_id": r["rule_id"], "skill": r["skill"], "title": r["title"]})
    return rules[:3]


_CASE = {}
_MARKET = {}


def _market_for(ev, ctx):
    """market-skill 统一语义层：按当前市况/题材/板高/时段/信号名取 top2。
    只作情境提示与失效提醒，不在未校准时改分数/方向（项目 11/10 约束）。"""
    key = (str(ev.get("sig") or ""), str(ev.get("sig_name") or ""), str(ev.get("detail") or "")[:120],
           str(ctx.get("theme_name") or ""), str(ctx.get("theme_phase") or ""), int(ctx.get("board") or 0),
           str(ctx.get("time_slot") or ""), str((ctx.get("intraday_regime") or {}).get("market_tag") or ""))
    if key in _MARKET:
        return _MARKET[key]
    try:
        import market_knowledge as MK
        ir = ctx.get("intraday_regime") or {}
        b = ctx.get("board")
        try:
            bn = int(str(b).replace("板", "")) if b not in (None, "", 0, "0") else 0
        except ValueError:
            bn = 0
        q = {
            "market": ir.get("market_tag") or ctx.get("market_now") or "",
            "emotion": ir.get("market_tag") or ctx.get("theme_phase") or "",
            "theme": ctx.get("theme_name") or "",
            "theme_stage": ctx.get("theme_phase") or "",
            "board": f"{bn}板" if bn else "",
            "timing": ctx.get("time_slot") or "",
            "pattern": ev.get("sig_name") or "",
            "text": " ".join(str(x) for x in (ev.get("sig_name"), ev.get("detail"),
                                              ctx.get("theme_name"), ctx.get("theme_phase")) if x),
        }
        rows = MK.match(q, top=2)
        _MARKET[key] = [{"id": r["id"], "title": r["title"][:120], "status": r["status"],
                         "action": (r.get("action") or r.get("rule") or "")[:240],
                         "why": r.get("why") or [], "evidence": r.get("evidence") or {},
                         "polarity": r.get("polarity")} for r in rows]
    except Exception as e:  # noqa: BLE001
        _MARKET[key] = [{"error": f"{type(e).__name__}: {e}"[:160]}]
    return _MARKET[key]


def _case_hint(ev, ctx, action):
    """11/10：只在实际买/卖信号上查相似案例；复用 ontology.case_retrieval，不另造检索。
    输出含同情境格子、正负样本、T+1/T+3 结果；失败显式记录，不静默。"""
    if action not in ("buy", "sell"):
        return None
    code, D = str(ev.get("code") or ""), str(ctx.get("D") or "")
    if not code or not D:
        return None
    key = (code, D, action, ev.get("px"), str(ctx.get("time_slot") or ""))
    if key not in _CASE:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "core"))
            import case_retrieval as CR
            q = CR.query_situation(code, D, side="买" if action == "buy" else "卖",
                                   px=ev.get("px"), t=ctx.get("t"))
            R = CR.retrieve(q)
            text = CR.render(R)
            _CASE[key] = {"text": text[:1400], "n": R.get("n_dp"),
                          "summary": next((x for x in text.splitlines() if "正率" in x), "")}
        except Exception as e:   # noqa: BLE001
            _CASE[key] = {"error": repr(e)}
    return _CASE[key]


def grade(ev, ctx):
    """事件 + 情境 → 分级判决"""
    sig = ev.get("sig") or ""
    spec_key = sig
    if sig == "S4a":   # 11/8: 同一炸板事件, 持仓=风险(卖), 空仓=低吸(买)
        spec_key = "S4a_hold" if ev.get("hold") else "S4a_dip"
    spec = SPEC.get(spec_key)
    if not spec:
        return _default(ev, ctx)
    f = _features(ev, ctx)
    score, reasons = _score(spec, f)
    kl = _kline(ev, ctx)
    ks, kr = _kline_score(kl)
    if ks:
        score += ks
        reasons.append(kr)
    elif kl:
        hi = kl.get("之后最高") or {}
        reasons.append(f"K线相似 n={kl.get('样本')} 之后最高中位{hi.get('中位')}%（>0 {hi.get('>0比例')}）")
    if score >= spec["a"]:
        g = "a"
    elif score <= spec["c"]:
        g = "c"
    else:
        g = "b"
    # 11/10：新底座只补充情境理由与失效提醒，不在未校准前改分数/方向。
    mt = ctx.get("prev_market_tag")
    if mt in ("冲高回落", "跳水"):
        reasons.append(f"昨日大盘{mt}")
    t1o = ctx.get("t1_order_prev") or {}
    if t1o.get("hi_in_first30") and (t1o.get("pullback") or 0) < -1:
        reasons.append(f"昨日早盘冲高后回落{t1o['pullback']:+.1f}%")
    ac = ctx.get("auction_ctx") or {}
    if ac.get("条件"):
        reasons.append(f"{ac['条件']} 当日收{ac.get('当日收')}")
    d = spec["dir"]
    action = "buy" if (d == "buy" and g == "a") else "sell" if (d == "sell" and g == "a") else \
             "watch" if g == "b" else ("avoid" if d == "buy" else "hold")
    case_hint = _case_hint(ev, ctx, action)
    if case_hint and case_hint.get("summary"):
        reasons.append("相似案例 " + case_hint["summary"])
    market_rules = _market_for(ev, ctx)
    if market_rules and not market_rules[0].get("error"):
        reasons.append("市场统计 " + "；".join(
            f"{x['id']} {x['title'][:36]}" for x in market_rules))
    if d == "buy" and g == "a" and ev.get("hold") and spec.get("a_hold"):
        action = spec["a_hold"]   # 11/8: 弱买点持仓时只持有, 不加仓
    if d == "buy" and g == "c" and ev.get("hold") and spec.get("c_hold"):
        ok = True
        if spec.get("c_hold_board"):   # 11/8: S3 只在二板以上卖; 首板/无板持有更好
            ok = f.get("board_prev_bin") in spec["c_hold_board"]
        action = spec["c_hold"] if ok else "hold"   # 持仓但不该卖 -> 不卖出
    # 置信: 分值与样本无关, 只是规则置信; 真概率由 signal_odds 提供
    conf = 0.5 + max(-0.3, min(0.3, score / 10))
    opponent_levels = None
    try:
        import opponent_model as OM
        px0 = float(ev.get("px") or 0)
        pct0 = ctx.get("pct")
        prev0 = px0 / (1 + pct0 / 100) if px0 and pct0 is not None and pct0 > -99 else None
        opponent_levels = OM.mechanical_levels(px0, prev=prev0,
                                               vw=(ctx.get("intraday_path") or {}).get("vwap")) if px0 else None
    except Exception as e:   # noqa: BLE001
        reasons.append(f"对手盘模型失败:{type(e).__name__}")
    return {
        "grade": g,
        "action": action,
        "side": "buy" if action == "buy" else "sell" if action == "sell" else "none",
        "score": round(score, 2),
        "confidence": round(conf, 2),
        "reasons": reasons,
        "invalid_if": spec.get("invalid") or [],
        "rule_ids": _rules_for(ev, ctx),
        "prob": _prob(ev, ctx),
        "t1": _t1(ev),
        "kline": kl,
        "exit_plan": _exit_plan(ctx),
        "order_plan": _order_plan(ev, ctx, action, _exit_plan(ctx)),
        "n": None,
        "note": spec.get("note", ""),
        "features": f,
        "case_hint": case_hint,
        "market_rules": market_rules,
        "opponent_levels": opponent_levels,
    }
