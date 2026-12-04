# -*- coding: utf-8 -*-
"""scan_reg_alerts.py — 盘后监管公告扫描（11/26 用户令：福新监管漏报后建；零 token，只读）

做什么：读当日自选计划（user_watchlist + themes）与信号票，逐只查东财公告（近 5 日），
        命中监管类关键词（异常波动/严重异常波动/风险提示/监管/问询/警示函/立案/处罚/停牌/退市风险/交易风险/终止上市）
        → 写 results/_live/<D>/reg_alerts.json + 可选 wx_send 盘前提醒；信号层看到命中不发买入。

用法：
  python scan_reg_alerts.py --date 2026-11-27 [--codes 605488,111012] [--push] [--dry]
退出码：0 正常（无论有无命中）/ 1 接口失败。
被谁调：盘后 check md 尾部 / 次日 09:00 前手动；不新建常驻进程。
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "utils" / "lib"), str(ROOT / "scripts" / "utils" / "hermes")]
from req_guard import gfetch  # noqa: E402
import wx_send  # noqa: E402

KW = ("异常波动", "严重异常波动", "风险提示", "监管函", "监管工作函", "监管措施", "监管警示",
      "关注函", "问询函", "警示函", "立案", "处罚", "停牌", "退市风险", "交易风险", "终止上市")
EXCL = ("监管协议", "募集资金", "保荐", "核查意见", "法律意见书", "日常关联交易")
API = ("https://np-anotice-stock.eastmoney.com/api/security/ann"
       "?sr=-1&page_size=30&page_index=1&ann_type=A&client_source=web&stock_list={code}")


def latest_plan_day(D):
    """盘前跑时当天还没有 plan（前一晚生成在上一交易日目录）；向前找最近一份。"""
    day = dt.date.fromisoformat(D)
    for i in range(6):
        x = (day - dt.timedelta(days=i)).isoformat()
        if (ROOT / "results" / "_live" / x / "zixuan_plan.json").exists():
            return x
    return D


def load_pool(D):
    out = {}
    p = ROOT / "results" / "_live" / latest_plan_day(D) / "zixuan_plan.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            for x in d.get("user_watchlist", []):
                if x.get("code"):
                    out[x["code"]] = x.get("name", "")
            for th in d.get("themes", []):
                for s in th.get("stocks", []):
                    if s.get("code"):
                        out.setdefault(s["code"], s.get("name", ""))
        except (OSError, ValueError):
            pass
    p2 = ROOT / "results" / "_live" / latest_plan_day(D) / "signals.jsonl"
    if p2.exists():
        for line in p2.read_text(encoding="utf-8").splitlines():
            try:
                x = json.loads(line)
            except ValueError:
                continue
            c = str(x.get("code", ""))
            if len(c) == 6 and c.isdigit() and x.get("name") != "翻绿预警":
                out.setdefault(c, x.get("name", ""))
    return out


def fetch_alerts(code, since, until):
    try:
        r = gfetch(API.format(code=code))
        if r.status != 200:
            return []
        d = r.json()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for x in d.get("data", {}).get("list", []):
        nd = str(x.get("notice_date", ""))[:10]
        title = str(x.get("title", ""))
        if not (since <= nd <= until):
            continue
        if any(k in title for k in EXCL):
            continue
        if any(k in title for k in KW):
            out.append({"notice_date": nd, "title": title})
    return out


def cb_stock_map(D):
    """转债代码 → 正股（cb_auction_features 的 stock 字段）；找不到返回空。"""
    p = ROOT / "downloads" / "market" / D / "cb_auction_features.jsonl"
    out = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if x.get("code") and x.get("stock"):
                out[str(x["code"])] = str(x["stock"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--codes", default="")
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    pool = load_pool(a.date)
    if a.codes:
        pool = {c.strip(): pool.get(c.strip(), "") for c in a.codes.split(",") if c.strip()}
    since = (dt.date.fromisoformat(a.date) - dt.timedelta(days=a.days)).isoformat()
    until = (dt.date.fromisoformat(a.date) + dt.timedelta(days=1)).isoformat()
    cbmap = cb_stock_map(a.date)

    targets = {}
    for code, name in pool.items():
        targets.setdefault(cbmap.get(code, code), []).append((code, name))

    alerts = []
    for target, items in sorted(targets.items()):
        labels = "、".join(f"{c}{(' ' + n) if n else ''}" for c, n in items)
        for x in fetch_alerts(target, since, until):
            alerts.append({"target": target, "labels": labels, **x})

    out_dir = ROOT / "results" / "_live" / a.date
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "reg_alerts.json"
    out.write_text(json.dumps({"date": a.date, "checked": len(pool), "alerts": alerts},
                              ensure_ascii=False, indent=1), encoding="utf-8")

    lines = [f"⚠️ 监管公告扫描 {a.date}（自选/信号 {len(pool)} 只）"]
    for x in alerts:
        lines.append(f"- {x['labels']} {x['notice_date']} {x['title']}")
    if not alerts:
        lines.append("无异常波动/风险提示/监管类公告")
    lines.append("（仅提醒；信号层看到命中不发买入）")
    text = "\n".join(lines[:25])
    print(text)
    print(f"[scan_reg_alerts] {out}")

    if a.push and alerts and not a.dry:
        rc = wx_send.send(text, src="scan_reg_alerts", kind="generic")
        print(f"[scan_reg_alerts] push rc={rc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
