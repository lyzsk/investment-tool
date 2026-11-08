# -*- coding: utf-8 -*-
"""paperline/chain.py — 模拟盘 01→06 链的公共入口。

与 liveline 的边界：
- liveline：咨询/线程/失效提醒/重判，不写模拟账；
- paperline：模拟盘 02→06、执行器策略、订单/账本/撮合。

本入口暂复用旧 `chain_steps.run/replay` 实现，避免改名时改变行为；
共享事实/人格/分钟线在 `chain/common.py`，不是两条链各一份。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "chain"))
from chain_steps import ASK, run, replay, main  # noqa: E402,F401
import common as _common  # noqa: E402
pool, names, prev_close, mimic_stats, auction_snap, feat = (
    _common.pool, _common.names, _common.prev_close, _common.mimic_stats, _common.auction_snap, _common.feat)
LAST_ROWS, LAST_FEATS = _common.LAST_ROWS, _common.LAST_FEATS


def build_01(*a, **k):
    """11/7: 测试/调用方 monkeypatch chain.pool / chain.feat 时，同步到 common 的全局，保持旧行为。"""
    op, of = _common.pool, _common.feat
    _common.pool, _common.feat = pool, feat
    try:
        return _common.build_01(*a, **k)
    finally:
        _common.pool, _common.feat = op, of

__all__ = ["ASK", "run", "replay", "main", "build_01", "pool", "names", "prev_close",
           "mimic_stats", "auction_snap", "feat", "LAST_ROWS", "LAST_FEATS"]


if __name__ == "__main__":
    main()
