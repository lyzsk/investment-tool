# -*- coding: utf-8 -*-
"""live v2 独立 runtime / v1 总闸离线测试：零模型、零网络、零真实进程启停。"""
import os
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
                str(ROOT / "scripts" / "paperline"), str(ROOT / "scripts" / "utils" / "lib")]
import runtime as R
import fleet as F


def main():
    # v1 模式下 v2 runtime 完全不动。
    with patch.object(R, "mode", return_value="v1"), patch.object(R, "start") as st:
        assert R.ensure("2026-11-02", "09:30") == []
        st.assert_not_called()

    # v2 到点只拉两个机械组件，不包含 orchestrator / executor。
    with patch.object(R, "mode", return_value="v2"), patch.object(R, "running", return_value=[]), \
            patch.object(R, "start", side_effect=[[101], [102]]) as st, \
            patch("a_rules._is_trade_day_fallback", return_value=True):
        assert R.ensure("2026-11-02", "08:54") == [101, 102]
        scripts = [x.args[0] for x in st.call_args_list]
        assert scripts == ["services/liveline/internal/signals.py", "utils/hermes/push_bus.py"]
        assert all("orchestrator" not in x and "executor" not in x for x in scripts)

    # 已运行时不重复拉；非运行时段不拉。
    with patch.object(R, "mode", return_value="v2"), patch.object(R, "running", return_value=[201, 202]), \
            patch.object(R.subprocess, "Popen") as pop, patch("a_rules._is_trade_day_fallback", return_value=True):
        assert R.ensure("2026-11-02", "09:30") == []
        pop.assert_not_called()
    with patch.object(R, "mode", return_value="v2"), patch.object(R, "start") as st:
        assert R.ensure("2026-11-02", "16:00") == []
        st.assert_not_called()

    # 总模式=v2 时，旧 fleet 即使 PAPER_FLEET=1 也不能进入旧拉起逻辑。
    def flags(name, default=""):
        return {"LIVE_RUNTIME": "v2", "PAPER_FLEET": "1"}.get(name, default)
    with patch.object(F, "flag", side_effect=flags), patch.object(F, "orch_alive") as alive:
        assert F.ensure("2026-11-02") is None
        alive.assert_not_called()

    # 切回 v1 才保留原 ensure 路径。
    flags = lambda name, default="": {"LIVE_RUNTIME": "v1", "PAPER_FLEET": "1"}.get(name, default)
    with patch.object(F, "flag", side_effect=flags), patch.object(F, "orch_alive", return_value=True) as alive, \
            patch("a_rules._is_trade_day_fallback", return_value=True):
        assert F.ensure("2026-11-02") is None
        alive.assert_called_once_with()

    print("PASS: live v2 runtime 独立、机械组件幂等、v1/v2 ensure 互斥")


if __name__ == "__main__":
    main()
