# -*- coding: utf-8 -*-
"""tdx_guard.py — 通达信(pytdx) TCP 行情防护（11/7 用户令：所有外网访问防封）

req_guard 主要管 HTTP；通达信是 TCP 长连接，不能靠 URL 扫描覆盖。
本模块包一层 TdxHq_API/TdxExHq_API：connect 与所有 get_* 调用统一记账、限速、失败分类、连败熔断；
服务器仍由业务层轮换。None=连接/服务异常(UNAVAILABLE, 计连败)；空列表/0=NO_DATA(不熔断)；
异常原样返回/抛出语义不变（pytdx raise_exception=False 时 None 原样返回）。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
from req_guard import guard, FAIL  # noqa: E402


def call(host, port, fn):
    g = guard("tdx")
    g._pre()   # 统一共享 downloads/_guard 的间隔/日预算/熔断状态
    try:
        v = fn()
    except Exception as e:   # noqa: BLE001
        g.fail(FAIL.UNAVAILABLE, f"{host}:{port} {type(e).__name__}: {e}"[:180])
        raise
    if v is None:
        g.fail(FAIL.UNAVAILABLE, f"{host}:{port} 返回 None(疑断线/服务异常)")
    elif v == [] or v == 0:
        g.fail(FAIL.NO_DATA, f"{host}:{port} 空结果")
    else:
        g.ok()
    return v


class _Wrap:
    api_cls = None

    def __init__(self, *args, **kw):
        self._api = self.api_cls(*args, **kw)
        self._host, self._port = "", 0

    def connect(self, host, port, *a, **kw):
        self._host, self._port = str(host), int(port)
        return call(self._host, self._port, lambda: self._api.connect(host, port, *a, **kw))

    def disconnect(self):
        return self._api.disconnect()

    def __getattr__(self, name):
        attr = getattr(self._api, name)
        if callable(attr) and name.startswith("get_"):
            def wrapped(*a, **kw):
                return call(self._host, self._port, lambda: attr(*a, **kw))
            return wrapped
        return attr


def HQ(*args, **kw):
    from pytdx.hq import TdxHq_API
    cls = type("GuardedTdxHq", (_Wrap,), {"api_cls": TdxHq_API})
    return cls(*args, **kw)


def ExHQ(*args, **kw):
    from pytdx.exhq import TdxExHq_API
    cls = type("GuardedTdxExHq", (_Wrap,), {"api_cls": TdxExHq_API})
    return cls(*args, **kw)
