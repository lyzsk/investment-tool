# -*- coding: utf-8 -*-
"""alert_20261106.py — 11/6 持仓破位/减仓提醒（用户令；零 token；5 秒轮询，微信推送）

背景：11/6 盘前外围 AI 硬件 −13%、KOSPI −8.55%，A50 期货 −1.86%；
      持仓 6 只按 11/5 收盘价挂关键位，破位/反抽减仓各推一次，15:00 退出。
取价：新浪批量（6 只一次请求，每 5 秒 ≈0.2 次/秒，低于封禁阈值）。
"""
import datetime as dt
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
from req_guard import gfetch  # noqa: E402

PY = ROOT / "scripts" / ".venv" / "Scripts" / "python.exe"
LOG = ROOT / "scripts" / "temp" / "alert_20261106.log"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# 11/5 收盘价（涨跌幅基准）
PREV = {
    "sh601988": 6.77, "sh603955": 30.35, "sh600838": 11.61,
    "sh603248": 18.25, "sz002805": 14.49, "sz002708": 20.69,
}
# code: (name, stop, [(trim_price, 建议), ...])
ZONES = {
    "sh601988": ("中国银行", 6.66, [(6.85, "反抽减 500-1000"), (6.90, "反抽再减 500")]),
    "sh603955": ("大千生态", 29.01, [(31.77, "到成本 31.77 出 200-400")]),
    "sh600838": ("上海九百", 11.41, [(11.80, "反抽减 300"), (12.00, "反抽再减 300")]),
    "sh603248": ("锡华科技", 18.05, [(18.55, "到成本 18.55 出 300")]),
    "sz002805": ("丰元股份", 13.90, [(14.87, "反抽减 350"), (15.00, "反抽再减 350")]),
    "sz002708": ("光洋股份", 19.54, [(21.49, "+3.9% 减 150-300 保护利润")]),
}


def log(*a):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{dt.datetime.now():%H:%M:%S}] " + " ".join(str(x) for x in a) + "\n")


def wx(msg):
    subprocess.Popen([str(PY), "-X", "utf8", str(ROOT / "scripts" / "utils" / "hermes" / "wx_send.py"), msg,
                      "--raw", "--force", "--src", "alert_20261106", "--wait", "600"],
                     cwd=ROOT, creationflags=NOWIN, stdout=open(LOG, "a", encoding="utf-8"),
                     stderr=subprocess.STDOUT)
    log("推送", msg[:100].replace("\n", " "))


def quote():
    req = urllib.request.Request("https://hq.sinajs.cn/list=" + ",".join(ZONES),
                                 headers={"Referer": "https://finance.sina.com.cn"})
    raw = gfetch("https://hq.sinajs.cn/list=" + ",".join(ZONES),
                 headers={"Referer": "https://finance.sina.com.cn"}, timeout=5).text("gbk")
    out = {}
    for line in raw.splitlines():
        if '"' not in line:
            continue
        full = line.split("=", 1)[0].strip().split("_")[-1]
        x = line.split('"')[1].split(",")
        try:
            out[full] = {"name": x[0], "prev": float(x[2]), "p": float(x[3])}
        except (ValueError, IndexError):
            continue
    return out


def main():
    if "--check" in sys.argv:
        q = quote()
        for c, v in q.items():
            if c in PREV:
                print(c, v["name"], v["p"], f"{(v['p']/PREV[c]-1)*100:+.2f}%")
        missing = [c for c in ZONES if c not in q]
        print("MISSING", missing)
        return

    fired = set()
    log("开始", " ".join(f"{v[0]} 止损{v[1]}" for v in ZONES.values()))
    # 启动断言：键必须匹配，否则立刻告警，不静默空跑
    try:
        q0 = quote()
        missing = [c for c in ZONES if c not in q0]
        if missing:
            log("KEY_MISMATCH", missing, "got", list(q0)[:6])
            wx(f"【持仓提醒脚本异常】代码键不匹配 {missing}，今天不会触发，请检查 alert_20261106.py。")
            return
        log("启动键校验通过", {c: q0[c]["p"] for c in ZONES})
    except Exception as e:  # noqa: BLE001
        log("启动取价失败", repr(e)[:120])

    while dt.datetime.now().strftime("%H:%M") < "15:00":
        try:
            q = quote()
        except Exception as e:  # noqa: BLE001
            log("取价失败", repr(e)[:80])
            time.sleep(10)
            continue
        for c, (name, stop, trims) in ZONES.items():
            v = q.get(c)
            if not v or v["p"] <= 0:
                continue
            p = v["p"]
            key = f"{c}:stop"
            if p <= stop and key not in fired:
                fired.add(key)
                wx(f"【破位提醒】{name}({c[2:]}) 现价 {p:.2f} ({(p/PREV[c]-1)*100:+.1f}% vs 昨收) "
                   f"跌破 {stop:.2f}；按计划处理，别在最低点追卖，等第一波反抽不收回再走。")
            for tp, act in trims:
                key = f"{c}:{tp}"
                if p >= tp and key not in fired:
                    fired.add(key)
                    wx(f"【减仓区】{name}({c[2:]}) 现价 {p:.2f} ({(p/PREV[c]-1)*100:+.1f}% vs 昨收) "
                       f"到 {tp:.2f}；{act}。")
        time.sleep(5)
    log("15:00 退出")


if __name__ == "__main__":
    main()
