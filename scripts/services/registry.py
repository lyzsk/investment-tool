# -*- coding: utf-8 -*-
"""services/registry.py — 工具名 → 业务服务函数（api/cli 的唯一注册表）。"""
from services import document, kline, lhb, liveline, market, mentor, review, theme, trade

TOOLS = {
    "market.collect": market.collect,
    "market.compute": market.compute,
    "market.scan": market.scan,
    "market.rotation": market.rotation,
    "market.situation_match": market.situation_match,
    "market.knowledge": market.knowledge,
    "market.knowledge_build": market.knowledge_build,
    "lhb.collect": lhb.collect,
    "lhb.query": lhb.query,
    "mentor.collect": mentor.collect,
    "mentor.query": mentor.query,
    "mentor.build": mentor.build,
    "mentor.leg_verify": mentor.leg_verify,
    "document.collect": document.collect,
    "document.build": document.build,
    "document.backfill_status": document.backfill_status,
    "liveline.decide": liveline.decide,
    "liveline.signal": liveline.signal,
    "review.score": review.score,
    "review.plan": review.plan,
    "review.deviation": review.deviation,
    "review.cards": review.cards,
    "review.health": review.health,
    "review.kline_score": review.kline_score,
    "decision.why": review.decision_why,
    "decision.replay": review.decision_replay,
    "decision.queue": review.decision_queue,
    "decision.attribute": review.decision_attribute,
    "decision.score": review.decision_score,
    "trade.settle": trade.settle,
    "trade.reconcile_fills": trade.reconcile_fills,
    "trade.holdings": trade.holdings,
    "theme.build": theme.build,
    "theme.board": theme.board,
    "kline.inbox": kline.inbox,
    "kline.score": kline.score,
    "kline.shapes": kline.shapes,
}


def get(name):
    fn = TOOLS.get(name)
    if not fn:
        raise KeyError(f"未知工具 {name}，可用: {', '.join(sorted(TOOLS))}")
    return fn
