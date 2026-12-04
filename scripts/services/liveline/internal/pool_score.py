# -*- coding: utf-8 -*-
"""pool_score.py — 采集池 ↔ 盯盘池的升级/降级评分(11/8 建, 零 token)

用户 11/8: 项目优势是"tzzb 高手 + 视频 + skill + md + 财联社 → 知道重点票", 但人为观察有疏漏;
代码用 3 秒采集 + 1 分钟 K 线 + 无情绪, 应该比纯概率更准。所以池子进出不能只看活跃度, 要看:
  ① 活跃度(现有 Picker.score: 碰涨停 / 涨跌幅÷振幅 / 成交额÷平时 − 已推次数)
  ② 信号质量(该票近 N 天出过的信号 a/b/c 分布)
  ③ 情境匹配(当前 grade/prob 是否支持; 由调用方传)
  ④ 身份(持仓 / 点名 / 导师操作 / 聚焦卡) — 不降级
  ⑤ 滞回: 升级连续 2 次过线, 降级连续 3 次低线; 每日切换上限; 冷却期

本模块只做评分/状态机, 不读行情、不推送; Picker 调用它。
"""
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = ROOT / "results" / "_live"

_QUAL = {"t": 0.0, "map": {}}
UP_N, DOWN_N = 1, 3   # 11/9: 进池 2→1(一次过线就进, 原来要连续 2 次 + 600 秒, 太慢); 降级仍要连续 3 次
COOLDOWN = 300        # 交易秒; 11/9: 600→300
MAX_SWITCH_DAY = 100   # 仅保留计数/监控；11/10 起不再作为硬闸，避免换手时池子冻结；噪声由 COOLDOWN + 升降级滞回控制
ACT_TH = 1.0            # 11/9 修复: 3.0→1.0; Picker 已按 3.0 选过一轮, gate 再卡 3.0 等于双重过滤, 到 14:00 后池子冻结在 8 只


def quality_map(D, days=10):
    """过去 N 天每只票的信号质量: a=+2, b=0, c=-1; 返回 {code: {n,a,b,c,score}}"""
    if time.time() - _QUAL["t"] < 600 and _QUAL["map"]:
        return _QUAL["map"]
    out = {}
    ds = sorted(d.name for d in LIVE.glob("20*") if d.is_dir() and d.name < D)[-days:]
    for d in ds:
        f = LIVE / d / "signals.jsonl"
        if not f.exists():
            continue
        try:
            for line in f.open(encoding="utf-8"):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                g = (e.get("grade") or {}).get("grade")
                o = e.get("odds") or {}
                if g in ("a", "b", "c"):
                    qv = {"a": 2, "b": 0, "c": -1}[g]
                elif o.get("p") is not None:   # 11/8 前的历史事件没有 grade, 用 odds.p 回退
                    qv = max(-1.0, min(1.0, (float(o["p"]) - 0.5) * 2))
                else:
                    continue
                c = str(e.get("code") or "")
                z = out.setdefault(c, {"n": 0, "a": 0, "b": 0, "c": 0, "score": 0})
                z["n"] += 1
                z[g if g in ("a", "b", "c") else "b"] += 1
                z["score"] += qv
        except OSError:
            continue
    for z in out.values():
        z["score"] = round(z["score"] / max(1, z["n"]), 2)   # 平均每条信号的质量分
    _QUAL.update(t=time.time(), map=out)
    return out


def is_key(code, tags=None):
    """持仓 / 点名 / 导师操作 / 聚焦卡 = 不降级"""
    tags = set(tags or [])
    return bool(tags & {"持仓", "你点名", "导师T", "盘前提到"})


def upgrade_score(base, qual=None, key=False, context=0.0):
    """综合分: 活跃度 + 0.5×质量分 + 情境 + 身份加成"""
    q = (qual or {}).get("score", 0.0)
    return base + 0.5 * q + context + (3.0 if key else 0.0)


class PoolManager:
    """每只票的升级/降级状态机; 只处理"非身份票", 身份票永远在盯盘池"""
    def __init__(self):
        self.st = {}          # code -> {"up": n, "down": n, "since": x, "last_sig": x, "in_pool": bool}
        self.switches = 0
        self.day = None

    def _s(self, code):
        return self.st.setdefault(code, {"up": 0, "down": 0, "since": 0, "last_sig": -10 ** 9, "in_pool": False})

    def reset_day(self, D):
        if self.day != D:
            self.day, self.switches = D, 0

    def note_signal(self, code, x):
        self._s(code)["last_sig"] = x

    def update(self, code, score, xnow, key=False, context=0.0, named=False, holding=False):
        """→ True=留在/进入盯盘池, False=退出/不进入
        11/10 用户令：纯点名不再永久占位；已在池且 30 分钟无新信号可退回采集池。持仓永不因此退出。"""
        s = self._s(code)
        if key:
            idle = xnow - s["last_sig"] >= 1800
            if named and not holding and s["in_pool"] and idle and xnow - s["since"] >= COOLDOWN:
                s.update(in_pool=False, down=0, since=xnow)
                self.switches += 1
                return False
            s.update(up=0, down=0, in_pool=True)
            return True
        if score >= ACT_TH + 1:
            s["up"], s["down"] = s["up"] + 1, 0
        elif score < ACT_TH - 1:
            s["down"], s["up"] = s["down"] + 1, 0
        else:
            s["up"] = max(0, s["up"] - 1)
            s["down"] = max(0, s["down"] - 1)
        if not s["in_pool"]:
            if s["up"] >= UP_N and xnow - s["since"] >= COOLDOWN:
                s.update(in_pool=True, up=0, since=xnow, last_sig=xnow)
                self.switches += 1
                return True
            return False
        # 已在池: 降级
        idle = xnow - s["last_sig"] >= 1800
        if (s["down"] >= DOWN_N or idle) and xnow - s["since"] >= COOLDOWN:
            s.update(in_pool=False, down=0, since=xnow)
            self.switches += 1
            return False
        return True


def explain(qual):
    """给推送/日志用的一句话"""
    if not qual or not qual.get("n"):
        return "无历史信号"
    return f"近{qual['n']}条 a{qual['a']}/b{qual['b']}/c{qual['c']} 质量分{qual['score']:+.1f}"
