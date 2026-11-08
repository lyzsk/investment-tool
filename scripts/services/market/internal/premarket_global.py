# -*- coding: utf-8 -*-
"""premarket_global.py — 盘前外围映射: 隔夜美股(含 AI 硬件个股) + 亚太 + 纳指期货 → A股方向(11/4 用户批)

为什么: 11/4 盘前聚焦卡只推文化传媒/固态电池, 漏了当天最强的半导体封装/光模块/PCB ——
        隔夜 AMD+3.65% 等 AI 硬件大涨没人翻译成 A股方向。本模块补这层。
采集: 东财 push2(批量, ≤0.5 次/秒) —— 美股 AI 硬件个股 + 指数 / 亚太(KOSPI·日经·恒指) / 纳指期货(新浪 hf_NQ)
映射: 按正确的簇(拓扑申万口径): 半导体封装 / 光模块CPO / PCB·覆铜板 / AI服务器
输出: downloads/market/<日>/premarket_global.json —— 聚焦卡 premarket_focus.py 读它出"外围映射"节
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/market/internal/premarket_global.py [--date yyyy-MM-dd]
"""
import argparse
import datetime as dt
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
import sys
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
from req_guard import gfetch  # noqa: E402

UA_EM = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UA_SINA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}

# 美股 AI 硬件个股(东财 secid) → (名称, 板块标签)
US_AI = [("105.AMD", ("AMD", "半导体/CPU")), ("105.NVDA", ("英伟达", "AI芯片/GPU")),
         ("105.AVGO", ("博通", "半导体/定制芯片")), ("105.MU", ("美光", "存储")), ("106.TSM", ("台积电", "晶圆代工"))]
US_INDEX = [("100.NDX", "纳指100"), ("100.SPX", "标普500"), ("100.DJI", "道琼斯")]
ASIA = [("100.KS11", "韩国KOSPI"), ("100.N225", "日经225"), ("100.HSI", "恒生指数")]

# A股映射簇(申万口径; 代表票=该簇辨识度最高几只)
CLUSTERS = {
    "半导体封装": ["002156 通富微电", "600584 长电科技", "002185 华天科技"],
    "光模块CPO": ["300308 中际旭创", "300502 新易盛", "300394 天孚通信"],
    "PCB/覆铜板": ["002463 沪电股份", "600183 生益科技", "002916 深南电路"],
    "AI服务器": ["601138 工业富联", "000977 浪潮信息"],
}


def em_get(secids):
    u = ("https://push2.eastmoney.com/api/qt/ulist.np/get?secids=" + ",".join(s for s, _ in secids)
         + "&fields=f2,f3,f12,f14,f15,f16,f17,f18&fltt=2")
    r = gfetch(u, headers=UA_EM, timeout=15).json()
    out = {}
    for d in (r.get("data") or {}).get("diff") or []:
        out[d["f12"]] = {"name": d["f14"], "price": d["f2"], "pct": d["f3"],
                         "open": d.get("f17"), "high": d.get("f15"), "low": d.get("f16"), "pre": d.get("f18")}
    return out


def sina_nq():
    try:
        u = "https://hq.sinajs.cn/list=hf_NQ"
        raw = gfetch(u, headers=UA_SINA, timeout=10).text("gbk")
        p = raw.split('"')[1].split(",")
        price, pre, open_ = float(p[0]), float(p[7]), float(p[8])
        return {"price": price, "pct": round((price / pre - 1) * 100, 2), "open": open_,
                "from_open": round((price / open_ - 1) * 100, 2) if open_ else None}
    except Exception:
        return None


def build(day):
    us_ai = em_get(US_AI)
    time.sleep(0.6)
    us_idx = em_get(US_INDEX)
    time.sleep(0.6)
    asia = em_get(ASIA)
    nq = sina_nq()

    ai_pcts = [v["pct"] for v in us_ai.values() if v.get("pct") is not None]
    ai_avg = sum(ai_pcts) / len(ai_pcts) if ai_pcts else 0
    ai_map = {s.split(".")[1]: meta for s, meta in US_AI}   # f12 代码 → (名称, 板块)
    ai_detail = " / ".join(f"{ai_map.get(k, (v['name'], ''))[0]}{v['pct']:+.2f}%({ai_map.get(k, ('', ''))[1]})"
                           for k, v in us_ai.items())   # 连续事实: 个股+板块括号

    # 亚太接力判断
    asia_detail = []
    asia_weak = 0
    for k, v in asia.items():
        note = ""
        if v.get("open") and v.get("pre"):
            open_pct = (v["open"] / v["pre"] - 1) * 100
            note = f"(开{open_pct:+.1f}%→{v['pct']:+.1f}%)" if open_pct > 1 and v["pct"] < open_pct - 0.5 else ""
            if v["pct"] < 0 or (open_pct > 1 and v["pct"] < open_pct - 0.5):
                asia_weak += 1
        asia_detail.append(f"{v['name']}{v['pct']:+.2f}%{note}")
    nq_note = f"纳指期货{nq['pct']:+.2f}%" + (f"(较开盘{nq['from_open']:+.1f}%)" if nq.get("from_open") is not None else "") if nq else "纳指期货无"

    # 方向判断: 主看美股 AI 硬件板块强度; 亚太/期货只做风险备注, 不否决方向
    # 11/6: 原版只有强/一般两档, -13% 也写"一般" → 加偏弱/重挫两档, 避免弱市误读
    strong = ai_avg >= 1.5
    if strong:
        direction = "AI硬件(半导体封装/光模块CPO/PCB) 隔夜强 → 今日重点看"
    elif ai_avg <= -5:
        direction = "AI硬件隔夜重挫 → 今日回避追高, 只看低开反核/非AI方向"
    elif ai_avg <= -2:
        direction = "AI硬件隔夜偏弱 → 不作重点方向"
    else:
        direction = "AI硬件隔夜一般, 不作重点方向"
    risk = []
    if asia_weak:
        risk.append("亚太不接力")
    if nq and nq["pct"] < 0:
        risk.append(f"纳指期货{nq['pct']:+.1f}%跳水")
    risk_note = "；风险: " + "+".join(risk) + " → 高开后注意回落, 但不改方向" if risk and strong else ""

    clusters = {k: v for k, v in CLUSTERS.items()} if strong else {}
    # 聚焦卡 = 连续事实陈述(隔夜个股+板块 → 亚太 → 智能输出), 不是数据罗列
    focus = (f"隔夜: {ai_detail} → 美股AI硬件{ai_avg:+.2f}%"
             f"；亚太早盘: {' / '.join(asia_detail)} · {nq_note}"
             f"；→ {direction}"
             + ("，重点簇 " + " / ".join(f"{k}[{'/'.join(x.split()[1] for x in v)}]" for k, v in clusters.items()) if clusters else "")
             + risk_note)
    return {
        "date": day, "抓取时间": dt.datetime.now().isoformat(timespec="seconds"),
        "美股AI硬件": {"均值%": round(ai_avg, 2), "明细": ai_detail, "强": strong},
        "美股指数": {v["name"]: v["pct"] for v in us_idx.values()},
        "亚太": asia_detail, "纳指期货": nq_note,
        "方向": direction, "风险备注": risk_note,
        "重点簇": clusters,
        "聚焦卡一行": focus,
    }


def update_collect_pool(codes, day):
    """把重点簇代表票写进采集池自动段(collect_book_extra.txt), 接通 signal 断点(11/4: 通富微电等没进池 0 信号)"""
    # 11/5: 隔夜无强簇时也要重写(空名单), 否则会沿用上一晚的强簇票并挂着今天的日期
    f = ROOT / "scripts" / "config" / "collect_book_extra.txt"
    if not f.exists():
        return
    BEGIN, END = "# >>> 外围映射自动(premarket_global.py 生成, 别手改这段)", "# <<< 外围映射自动"
    lines = f.read_text(encoding="utf-8").splitlines()
    out, skip = [], False
    for l in lines:
        if l.startswith("# >>> 外围映射自动"):
            skip = True
            out.append(BEGIN)
            out.append(" ".join(sorted(codes)) + f"  # {day} 隔夜外围强簇代表票")
            continue
        if l.startswith("# <<< 外围映射自动"):
            skip = False
            out.append(END)
            continue
        if not skip:
            out.append(l)
    if not any(l.startswith("# >>> 外围映射自动") for l in out):
        out += [BEGIN, " ".join(sorted(codes)) + f"  # {day} 隔夜外围强簇代表票", END]
    f.write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    a = ap.parse_args()
    out = build(a.date)
    f = ROOT / "downloads" / "market" / a.date / "premarket_global.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    # 重点簇代表票 → 采集池(让 signal 能覆盖到)
    codes = [x.split()[0] for v in (out.get("重点簇") or {}).values() for x in v]
    update_collect_pool(codes, a.date)
    print(out["聚焦卡一行"])
    if codes:
        print(f"重点簇 {len(codes)} 票已写入采集池自动段: {' '.join(sorted(codes))}")
    print(f"→ {f}")


if __name__ == "__main__":
    main()
