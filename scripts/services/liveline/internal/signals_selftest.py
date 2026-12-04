# -*- coding: utf-8 -*-
"""signals_selftest.py — signals.py 的 S1~S7 构造序列自测(零 token、不读行情、不连库、不推送)

每个信号至少一正一反: 该触发时触发(且只触发这一个信号的这一条), 不该触发时不触发。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/liveline/internal/signals_selftest.py   (全过退出 0, 有失败退出 1)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import signals as S   # noqa: E402

D = "2099-01-05"


class FakeMeta:
    def __init__(self, **kw):
        self.m = {"prev": 10.0, "up": 11.0, "dn": 9.0, "tick": 0.01, "sigma": 0.005, "sigma_src": "构造", "name": "测试票"}
        self.m.update(kw)

    def get(self, c):
        return dict(self.m)

    def name(self, c):
        return "测试票"


def hms(x):
    return f"{x // 3600:02d}:{x % 3600 // 60:02d}:{x % 60:02d}"


def path(pts, vwap=None, step=3):
    """pts = [(t, 价, 累计量)], 两点间每 3 秒线性插值; 累计额 = 累计量 × vwap(给了 vwap 就固定均价线, 否则均价 = 价)"""
    rows = []
    for (t0, p0, v0), (t1, p1, v1) in zip(pts, pts[1:]):
        a, b = S.secs(t0), S.secs(t1)
        for x in range(a, b, step):
            f = (x - a) / (b - a)
            p, v = round(p0 + (p1 - p0) * f, 2), int(v0 + (v1 - v0) * f)
            rows.append(snap(hms(x), p, v, vwap))
    t, p, v = pts[-1]
    rows.append(snap(t, p, v, vwap))
    return rows


def snap(t, p, v, vwap=None, b1=None, k1=None):
    bp = b1 if b1 is not None else round(p - 0.01, 2)
    return {"s": "sz000001", "t": t, "p": p, "v": v, "a": v * (vwap if vwap else p), "b": [[bp, 100], [round(bp - 0.01, 2), 100]] + [[0, 0]] * 3,
            "k": [[k1 if k1 is not None else round(p + 0.01, 2), 100], [round(p + 0.02, 2), 100]] + [[0, 0]] * 3}


def auc(t, px, ub, us, matched=1000):
    return {"s": "sz000001", "t": t, "p": 0.0, "v": 0, "a": 0.0, "b": [[px, matched], [0.0, ub]] + [[0, 0]] * 3, "k": [[px, matched], [0.0, us]] + [[0, 0]] * 3}


def run(rows, **kw):
    det = S.Detector(D, FakeMeta(**kw))
    out = []
    for r in rows:
        out += det.feed(r)
    return out


FAIL = []


def check(name, evs, sig, want):
    got = [e for e in evs if e["sig"] == sig]
    ok = (len(got) >= 1) if want else (len(got) == 0)
    print(f"{'OK  ' if ok else 'FAIL'} {name}: 期望{'触发' if want else '不触发'} {sig}, 实得 {len(got)} 条" + (f" | {got[0]['t']} {got[0]['detail']}" if got else ""))
    if not ok:
        FAIL.append(name)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    S.P.update(S4_N=10, S7_X=6.0)   # 不读 yaml, 固定成 yaml 当前值, 自测不受用户改参数影响
    open25 = [snap("09:25:00", 10.0, 1000)]

    # S1: σ=0.5% → 阈 1%; 10.00 平 → 2 分钟跌到 9.85(-1.5%) → 30 秒拉到 9.95(收回 2/3, 均价 9.90 之上)
    base = [("09:31:00", 10.0, 10000), ("09:40:00", 10.0, 20000)]
    check("S1 正例", run(open25 + path(base + [("09:42:00", 9.85, 22000), ("09:42:30", 9.95, 23000)], vwap=9.9)), "S1", True)
    check("S1 反例: 90 秒后才拉回", run(open25 + path(base + [("09:42:00", 9.85, 22000), ("09:43:00", 9.86, 22500), ("09:43:30", 9.95, 23000)], vwap=9.9)), "S1", False)
    check("S1 反例: 拉回但在均价下", run(open25 + path(base + [("09:42:00", 9.85, 22000), ("09:42:30", 9.95, 23000)], vwap=10.0)), "S1", False)
    check("S1 反例: 跌 0.8% 不够 2σ", run(open25 + path(base + [("09:42:00", 9.92, 22000), ("09:42:30", 9.99, 23000)], vwap=9.9)), "S1", False)

    # S2: 均价 10.00; 10.10 待命 → 10.02 回到带内 → 3 分 30 秒在 9.98~10.02 → 10.05 回升
    s2 = [("09:40:00", 10.10, 10000), ("09:45:00", 10.02, 20000), ("09:48:30", 9.98, 25000), ("09:49:00", 10.05, 26000)]
    check("S2 正例", run(open25 + path(s2, vwap=10.0)), "S2", True)
    check("S2 反例: 带内跌破 -0.3%", run(open25 + path([("09:40:00", 10.10, 10000), ("09:45:00", 10.02, 20000), ("09:46:00", 9.95, 22000), ("09:48:30", 10.0, 25000), ("09:49:00", 10.05, 26000)], vwap=10.0)), "S2", False)
    check("S2 反例: 没先站上 +0.6%", run(open25 + path([("09:40:00", 10.04, 10000), ("09:45:00", 10.02, 20000), ("09:48:30", 9.98, 25000), ("09:49:00", 10.05, 26000)], vwap=10.0)), "S2", False)

    # S3: 开 10.00; 10 分钟冲到 10.50(+5%, 第一波放量) → 回落到 10.20(-2.9%) → 10:05 再到 10.45, 最后 5 分钟量 ≥ 70%
    w1 = [("09:30:00", 10.0, 1000), ("09:40:00", 10.5, 101000), ("09:50:00", 10.2, 121000)]
    check("S3 正例", run(open25 + path(w1 + [("10:00:00", 10.2, 131000), ("10:05:00", 10.45, 171000)])), "S3", True)
    check("S3 反例: 二次冲高缩量(5 分钟量 < 70%)", run(open25 + path(w1 + [("10:00:00", 10.2, 131000), ("10:05:00", 10.45, 141000)])), "S3", False)
    check("S3 反例: 第一波只涨 1%", run(open25 + path([("09:30:00", 10.0, 1000), ("09:40:00", 10.1, 101000), ("09:50:00", 9.85, 121000), ("10:00:00", 9.9, 131000), ("10:05:00", 10.08, 171000)])), "S3", False)

    # S4: 涨停 11.00; 封 → 开板 2 分钟 → 回封
    def board(open_sec):
        rows = open25 + [snap(hms(S.secs("10:00:00") + i * 3), 11.0, 1000 + i, b1=11.0, k1=0) for i in range(20)]
        x0 = S.secs("10:01:00")
        rows += [snap(hms(x0 + i * 3), 10.9, 2000 + i, b1=10.89) for i in range(max(1, open_sec // 3))]
        x1 = x0 + open_sec
        rows += [snap(hms(x1 + i * 3), 11.0, 5000 + i, b1=11.0, k1=0) for i in range(5)]
        return rows
    # 10/28: 10/25 起 S4 拆成 S4a 炸板(开板 ≥N 秒, N 动态约 15~18 秒) / S4b 回封动作(卖一涨停价挂单量下降) / S4p / S4c, 老的「S4 回封」用例跟着改
    check("S4a 正例: 封板后开板 2 分钟", run(board(120)), "S4a", True)
    check("S4a 反例: 开板 6 秒就回封(不算炸板)", run(board(6)), "S4a", False)
    check("S4a 反例: 没封过", run(open25 + path([("10:00:00", 10.9, 1000), ("10:05:00", 10.95, 2000)])), "S4a", False)

    # S5: 14:30 低点 10.00, 14:36 到 10.16(+1.6%)
    pre = [("14:20:00", 10.1, 1000), ("14:30:00", 10.0, 2000)]
    check("S5 正例", run(open25 + path(pre + [("14:36:00", 10.16, 3000)])), "S5", True)
    check("S5 反例: 只涨 1.4%", run(open25 + path(pre + [("14:36:00", 10.14, 3000)])), "S5", False)
    check("S5 反例: 低点后 12 分钟才到 +1.6%", run(open25 + path([("14:20:00", 10.1, 1000), ("14:44:00", 10.0, 2000), ("14:55:00", 10.15, 2500), ("14:56:30", 10.16, 3000)])), "S5", False)

    # S6: 09:20 撮合 10.00 → 09:22 10.31(+3.1%) 未匹配 买 500 > 卖 100
    check("S6 正例", run([auc("09:19:30", 9.9, 0, 0), auc("09:20:00", 10.0, 100, 200), auc("09:22:00", 10.31, 500, 100)]), "S6", True)
    check("S6 反例: 未匹配卖更多", run([auc("09:20:00", 10.0, 100, 200), auc("09:22:00", 10.31, 100, 500)]), "S6", False)
    check("S6 反例: 只抬 2.9%", run([auc("09:20:00", 10.0, 100, 200), auc("09:22:00", 10.29, 500, 100)]), "S6", False)
    check("S6 反例: 09:20 前的抬价不算", run([auc("09:16:00", 10.0, 100, 200), auc("09:19:00", 10.4, 500, 100)]), "S6", False)

    # S16~S18: 与原 S6 共用 09:20 基准和盘口事件流；抢跑是镜像，低吸/高抛在竞价定稿前按最终开幅再分层
    check("S16 正例", run([auc("09:20:00", 10.0, 200, 100), auc("09:22:00", 9.69, 100, 500)]), "S16", True)
    check("S16 反例: 未匹配买更多", run([auc("09:20:00", 10.0, 100, 200), auc("09:22:00", 9.69, 500, 100)]), "S16", False)
    check("S16 反例: 只压 2.9%", run([auc("09:20:00", 10.0, 100, 200), auc("09:22:00", 9.71, 100, 500)]), "S16", False)
    check("S17 正例: 拉回后仍低开", run([auc("09:20:00", 9.60, 100, 200), auc("09:24:50", 9.90, 500, 100)]), "S17", True)
    check("S17 反例: 09:24:30 前不报定稿低吸", run([auc("09:20:00", 9.60, 100, 200), auc("09:22:00", 9.90, 500, 100)]), "S17", False)
    check("S17 反例: 拉回到高开不算低吸", run([auc("09:20:00", 9.60, 100, 200), auc("09:24:50", 10.10, 500, 100)]), "S17", False)
    check("S17 正例: 未匹配额不足但匹配额过流动性闸", run([auc("09:20:00", 9.60, 100, 200), auc("09:24:50", 9.90, 500, 100, matched=10000)], amt1=10000), "S17", True)
    check("S17 反例: 未匹配和匹配额都不过流动性闸", run([auc("09:20:00", 9.60, 100, 200), auc("09:24:50", 9.90, 500, 100, matched=10000)], amt1=100000), "S17", False)
    check("S18 正例: 回落后仍高开", run([auc("09:20:00", 10.50, 200, 100), auc("09:24:50", 10.10, 100, 500)]), "S18", True)
    check("S18 反例: 回落到低开不算高抛", run([auc("09:20:00", 10.50, 200, 100), auc("09:24:50", 9.90, 100, 500)]), "S18", False)
    check("S18 反例: 只回落 2.9%", run([auc("09:20:00", 10.40, 200, 100), auc("09:24:50", 10.10, 100, 500)]), "S18", False)

    # S7: 开 10.00, 09:45 到 10.60(+6%)
    check("S7 正例", run(open25 + path([("09:30:00", 10.0, 2000), ("09:45:00", 10.6, 5000)])), "S7", True)
    check("S7 反例: 只到 10.59", run(open25 + path([("09:30:00", 10.0, 2000), ("09:45:00", 10.59, 5000)])), "S7", False)
    check("S7 反例: 10:01 才到", run(open25 + path([("09:30:00", 10.0, 2000), ("10:00:00", 10.5, 4000), ("10:01:00", 10.6, 5000)])), "S7", False)

    # S19/S20: T日首次冲板/跌停候选，60秒动量+动态价格带+成交额/盘口确认；触过板不重复报
    check("S19 正例: 首次冲板候选", run(open25 + path([("09:35:00", 10.75, 1000), ("09:36:00", 10.93, 100000)]), amt1=1000), "S19", True)
    check("S19 反例: 缩量接近涨停", run(open25 + path([("09:35:00", 10.75, 1000), ("09:36:00", 10.93, 100000)]), amt1=1000000000), "S19", False)
    check("S19 反例: 已触过板不重复", run(open25 + [snap("09:35:00", 11.0, 1000, b1=11.0, k1=0)] + path([("09:35:30", 10.80, 2000), ("09:36:00", 10.93, 100000)]), amt1=1000), "S19", False)
    check("S20 正例: 首次跌停候选", run(open25 + path([("09:35:00", 9.25, 1000), ("09:36:00", 9.05, 100000)]), amt1=1000), "S20", True)
    check("S20 反例: 跌幅和位置不够", run(open25 + path([("09:35:00", 9.25, 1000), ("09:36:00", 9.20, 100000)]), amt1=1000), "S20", False)

    # 节流: 同票同信号 30 分钟只记一次
    th = S.Throttle()
    e = lambda t: {"code": "000001", "sig": "S1", "t": t}   # noqa: E731
    r = [th.ok(e("10:00:00")), th.ok(e("10:20:00")), th.ok(e("10:31:00"))]
    ok = r == [True, False, True]
    print(f"{'OK  ' if ok else 'FAIL'} 节流 30 分钟: {r}")
    if not ok:
        FAIL.append("节流")
    # 排版: 持仓在前（11/22 后 compose 只出三态买入卡，测试事件必须带 grade=buy）
    g = {"action": "buy", "grade": "a", "confidence": 0.7, "invalid_if": ["跌破均价"], "prob": {"n": 50}}
    msg = S.compose([{"t": "10:12:03", "code": "000002", "name": "乙", "sig": "S2", "sig_name": "回踩均价线不破", "px": 3.56, "pct": 3.0, "grade": g},
                     {"t": "10:20:00", "code": "000001", "name": "甲", "sig": "S1", "sig_name": "急跌后拉起", "px": 7.09, "pct": 3.0, "grade": g}], D, {"000001"})
    ok = "甲" in msg and "乙" in msg and msg.index("甲") < msg.index("乙")
    print(f"{'OK  ' if ok else 'FAIL'} 推送排版持仓在前\n{msg}")
    if not ok:
        FAIL.append("排版")

    # 12/02 审计：等回踩只记录不推微信；买入卡照常，持仓/风险不受影响。
    wait_e = {"t": "10:12:03", "code": "000003", "name": "丙", "sig": "S11", "sig_name": "追涨", "px": 10.70, "pct": 7.0, "to_up": -3.0, "grade": g}
    ok = S._buy_card(wait_e, D) is None and "等回踩" not in S.compose([wait_e], D, set())
    print(f"{'OK  ' if ok else 'FAIL'} 等回踩只记录不推微信")
    if not ok:
        FAIL.append("等回踩只记录")

    # 12/03 盘前冒烟：09:35 起买入可推；09:34:59仍观察；不买入卡可生成。
    e935 = {"t": "09:35:00", "code": "000004", "name": "丁", "sig": "S7", "sig_name": "冲高到位", "px": 10.20, "pct": 2.0, "to_up": -7.27, "grade": g}
    e934 = dict(e935, t="09:34:59")
    buy_ok = (S._buy_card(e935, D) or [""])[0].startswith("【买入】") and S._buy_card(e934, D) is None
    S._STANCE["map"]["000004"] = "no_buy"
    no_buy = S._buy_card(e935, D)
    S._STANCE["map"].pop("000004", None)
    ok = buy_ok and bool(no_buy) and no_buy[0].startswith("【不买入】")
    print(f"{'OK  ' if ok else 'FAIL'} 09:35买入/不买入冒烟；09:34:59观察")
    if not ok:
        FAIL.append("09:35买入/不买入")

    print(f"\n{'全部通过' if not FAIL else '失败: ' + ', '.join(FAIL)}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
