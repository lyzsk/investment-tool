# -*- coding: utf-8 -*-
"""UserPromptSubmit：按关键词注入当前权威口径，不做行为分、不调用模型。"""
import json
import re
import sys

from hook_common import fail_open, log, stdin_json

EVENT = "prompt_context"

RULES = [
    (re.compile(r"挂单|条件单|卖单|买单|止损|仓位|改单|做\s*T", re.I),
     "【口径】先读 .claude/CLAUDE.md §9 与 order-skill 的 SKILL/INDEX。回落卖出：监控价≥价格，触发价=监控价×(1−幅度%)；反弹买入：监控价≤价格，触发价=监控价×(1+幅度%)。价格按绝对值（相对 T-1 收盘±x%）双写；先核 T+1/可用/数量，禁止凭记忆出单。"),
    (re.compile(r"T\+?1|T\+?0|信号|推送|盯盘池|采集池|炸板|回封", re.I),
     "【口径】先读 .claude/CLAUDE.md §2、§3、§6、§8 与当前 signal 实现。区分信号时间/处理时间/入队时间/真机回执；T+1 必须看次日开高低收和先冲高还是先破位，不能只报收盘均值。"),
    (re.compile(r"绕异动|严重异动|异动", re.I),
     "【口径】复用 scripts/services/liveline/internal/abnormal_deviation.py：区间复利涨幅−对应A指，滚动取最大；现行 U53 为10日100%/30日200%。观察线不是自动卖价，盘中可越线，核收盘是否压回及旧窗口滑出。"),
    (re.compile(r"复盘|核销|实盘|交割单|做\s*T|卖飞", re.I),
     "【口径】区分日初持仓自然涨跌、操作净贡献、做T、卖飞、新仓与费用。反事实以收盘为主，卖后最高不等于可成交价；T+N 未出数据写 pending。"),
]


def main():
    d = stdin_json()
    text = d.get("prompt") or ""
    for pattern, context in RULES:
        if pattern.search(text):
            out = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}
            print(json.dumps(out, ensure_ascii=False))
            log(EVENT, decision="inject", chars=len(context))
            return 0
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        fail_open(EVENT, exc)
        sys.exit(0)
