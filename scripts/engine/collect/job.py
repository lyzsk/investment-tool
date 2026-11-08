# -*- coding: utf-8 -*-
"""engine/collect/job.py — 采集 job spec（11/7 架构层；零 token）

一个 job 只描述“采什么/怎么采/写到哪”，不写源细节；源细节在 services/<域>/collect 的 adapter。
"""
from dataclasses import dataclass, field, asdict

DATASETS = {
    "order_book", "kline_day", "kline_minute", "auction_open", "auction_close", "mood",
    "panel", "global", "tick_flow", "lhb", "tzzb_leg", "cls_news", "cls_zaobao",
    "wechat_article", "bilibili_video", "quote_snapshot",
}
MODES = {"realtime", "history", "backfill", "repair"}


@dataclass
class JobSpec:
    dataset: str
    mode: str
    scope: str | list[str] = "market"
    source: str = ""
    sink: str = "file"
    cadence: str = "once"
    priority: str = "T2"
    as_of: str = ""
    params: dict = field(default_factory=dict)

    def validate(self):
        if self.dataset not in DATASETS:
            raise ValueError(f"未知 dataset: {self.dataset}")
        if self.mode not in MODES:
            raise ValueError(f"未知 mode: {self.mode}")
        if self.sink not in ("file", "db"):
            raise ValueError(f"未知 sink: {self.sink}")
        if self.priority not in ("T0", "T1", "T2", "T3"):
            raise ValueError(f"未知 priority: {self.priority}")
        return self

    def to_dict(self):
        return asdict(self)
