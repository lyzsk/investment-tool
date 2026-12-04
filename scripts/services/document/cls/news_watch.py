# -*- coding: utf-8 -*-
"""news_watch.py — 盘中重大新闻盯守（11/27 12:23 国常会漏报后建；用户 11/27 授权自拍）

做什么：每 5 分钟读当天财联社电报（业务库 cls_telegraph，Java 每分钟拉；只读），
        命中政策/监管/外盘重大关键词 → wx_send 即时提醒（只提醒，不给下单结论，带原文时间+链接）。
        同一事件每天只推首条；每天上限 12 条；交易日 09:00-15:05 之外不推（回放除外）。

用法：
  python news_watch.py [--date 2026-11-27] [--dry] [--since HH:MM:SS] [--max 12]
退出码：0 正常（无新/已推）/ 1 数据源失败。
被谁调：Windows 计划任务 NewsWatch（交易日 09:00-15:05 每 5 分钟）。
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [
    str(ROOT / "scripts" / "paperline" / "tools"),
    str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"),
    str(ROOT / "scripts" / "utils" / "hermes"),
]
import telegraph_now  # noqa: E402
import wx_send  # noqa: E402

STATE = ROOT / "scripts" / "utils" / "hermes" / "state" / "news_watch.json"
MAX_PER_DAY = 12

# 一级：政策/监管/稳市（按优先级；具体稳市词先于"国常会"，避免 12:24 汇金公告被 12:23 国常会去重掉）
L1 = [
    ("中央汇金", "稳市资金"),
    ("平准基金", "稳市资金"),
    ("国家队", "稳市资金"),
    ("降准", "货币政策"),
    ("降息", "货币政策"),
    ("印花税", "交易制度"),
    ("政治局会议", "政治局"),
    ("中央经济工作会议", "中央经济工作会议"),
    ("国常会", "国常会"),
    ("国务院常务会议", "国常会"),
    ("证监会", "证监会"),
    ("中国人民银行", "央行"),
    ("央行", "央行"),
    ("关税", "关税"),
    ("出口管制", "出口管制"),
    ("重大产业政策", "产业政策"),
]
FOREIGN_CB = ("欧洲央行", "日本央行", "英国央行", "韩国央行", "俄罗斯央行", "土耳其央行", "印度央行", "巴西央行")
# 二级：外盘异动（需数值；文本里出现这些词 + 百分比 ≥ 阈值）
L2 = [
    ("纳指期货", 1.5, "外盘"),
    ("美股期货", 1.5, "外盘"),
    ("纳斯达克", 1.5, "外盘"),
    ("KOSPI", 3.0, "外盘"),
    ("韩国综合指数", 3.0, "外盘"),
    ("日经", 3.0, "外盘"),
]
SKIP_TITLE = ("新闻精选", "早间新闻", "晚间新闻", "午间新闻")


def _now():
    return dt.datetime.now()


def _today():
    return _now().strftime("%Y-%m-%d")


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"date": "", "last_t": "", "keys": [], "count": 0, "sent": []}


def save_state(st):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def _pcts(txt):
    return [float(x) for x in re.findall(r"([+-]?\d+(?:\.\d+)?)\s*%", txt)]


def _gap_min(t1, t2):
    def _m(s):
        h, m = s.split(":")[:2]
        return int(h) * 60 + int(m)
    return abs(_m(t2) - _m(t1))


def match(txt):
    """→ (event_key, label) or None；同一条只取一个 key（优先级：政策 > 稳市 > 监管 > 外盘）。"""
    title = txt[:80]
    if any(s in title for s in SKIP_TITLE):
        return None
    for word, key in L1:
        if word in txt:
            if word == "央行" and any(x in txt for x in FOREIGN_CB):
                continue
            return key, word
    pcts = _pcts(txt)
    for word, thr, key in L2:
        if word in txt and pcts and max(abs(p) for p in pcts) >= thr:
            return key, word
    return None


def _title(txt):
    m = re.search(r"【(.+?)】", txt)
    return m.group(1) if m else re.sub(r"\s+", " ", txt)[:60]


def _similar(a, b):
    sa, sb = set(a), set(b)
    return len(sa & sb) / max(1, len(sa | sb)) > 0.4


def _incremental(title):
    return any(w in title for w in ("汇金", "平准", "国家队"))


def fmt(t, txt, url, label):
    title = _title(txt)
    body = re.sub(r"\s+", " ", txt)
    if len(body) > 420:
        body = body[:420] + "…"
    return (
        f"🔔【盘中要闻 {t[:5]}】{title}\n"
        f"{body}\n"
        f"财联社 {t} · {url}\n"
        f"（仅提醒，不给下单结论）"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--since", default="")
    ap.add_argument("--max", type=int, default=MAX_PER_DAY)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    date = a.date or _today()
    st = load_state()
    if st.get("date") != date:
        st = {"date": date, "last_t": "", "keys": [], "count": 0, "sent": []}
    if a.since:
        st["last_t"] = a.since

    # 时间窗：只在交易日盘中运行（--dry 回放不限制）
    if date == _today() and not a.dry:
        hm = _now().strftime("%H:%M")
        if not ("09:00" <= hm <= "15:05"):
            print(f"[news_watch] 非盘中断点 {hm}，跳过")
            return 0

    try:
        rows = telegraph_now._texts(date)
    except Exception as e:  # noqa: BLE001
        print(f"[news_watch] 电报源失败: {e}")
        return 1
    if not rows:
        print("[news_watch] 无电报")
        return 0

    pushed = 0
    for t, txt, url in rows:
        if t <= st["last_t"]:
            continue
        hit = match(txt)
        st["last_t"] = max(st["last_t"], t)
        if not hit:
            continue
        key, label = hit
        title = _title(txt)
        if key == "外盘" and any(w in title for w in ("收涨", "收跌", "收盘")):
            continue
        if key in st["keys"]:
            same = [s for s in st["sent"] if s["key"] == key]
            dup = any(_gap_min(s["t"], t) < 10 and
                      not (_incremental(title) and not _incremental(s.get("title", "")))
                      for s in same)
            if dup or len(same) >= 3:
                continue
        if st["count"] >= a.max:
            continue
        text = fmt(t, txt, url, label)
        if a.dry:
            print("=" * 60)
            print(text)
        else:
            rc = wx_send.send(text, src="news_watch", kind="generic")
            print(f"[news_watch] {t} {label} send rc={rc}")
            if rc != 0:
                continue
        st["keys"].append(key)
        st["count"] += 1
        st["sent"].append({"t": t, "key": key, "title": title, "url": url})
        pushed += 1

    if not a.dry:
        save_state(st)
    print(f"[news_watch] {date} 新推 {pushed} 条 / 今日累计 {st['count']} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
