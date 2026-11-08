"""sync_watchlist.py — 用户盯盘名单 watchlist.txt 跟真实持仓走(10/29 建)

10/29 盘前发现 watchlist.txt 还停在 10/26 的持仓, live_watch 09:10 盯的是旧票 → 启动时先用
pack.real_start(和实盘线同一份收盘快照)重写; 中国银行等 LIVE_EXCLUDE 也算(用户盯盘要看), 逆回购不算.
没有快照 / 读失败 → 不动旧文件, 退出码 1. 隐私: watchlist.txt 在 snapshots(已 gitignore).
用法: python -X utf8 scripts/services/trade/dfcf/sync_watchlist.py [--date yyyy-MM-dd] [--dry]
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "paperline"), str(ROOT / "scripts"), str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"), str(ROOT / "scripts" / "services" / "mentor" / "tzzb")]
WL = ROOT / "scripts" / "dfcf" / "snapshots" / "live" / "watchlist.txt"
WL_EXTRA = ROOT / "scripts" / "dfcf" / "snapshots" / "live" / "watchlist_extra.txt"   # 11/4 用户令: 手动点名盯盘(非持仓, 如国芳集团), 不被持仓同步抹掉
BANK_ONLY = {"601988"}   # 11/4 用户令: 银行板块最多只有中国银行在盯盘池; 其他银行股(如重庆银行)只进采集池


def _bank_names(day):
    """最新 security_master 里名称含'银行'的代码集(不含中国银行)"""
    days = sorted(p.name for p in (ROOT / "downloads" / "market").glob("20*") if p.name <= day and (p / "security_master.jsonl").exists())
    if not days:
        return set()
    out = set()
    for l in (ROOT / "downloads" / "market" / days[-1] / "security_master.jsonl").open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("secType") == "STOCK" and "银行" in str(r.get("name") or "") and r.get("code") not in BANK_ONLY:
            out.add(str(r["code"]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    import pack
    pack.LIVE_EXCLUDE = set()   # 实盘线去掉中国银行, 盯盘不去
    rs = pack.real_start(a.date)
    if not rs or not rs.get("positions"):
        print(f"sync_watchlist: {a.date} 之前没有可用的收盘持仓快照, watchlist.txt 不动")
        return 1
    codes = list(rs["positions"])
    banks = _bank_names(a.date) & set(codes)
    if banks:
        print(f"sync_watchlist: 银行板块过滤(只留中国银行) 剔除 {sorted(banks)}")
        codes = [c for c in codes if c not in banks]
    extra = []
    if WL_EXTRA.exists():
        extra = [c for c in dict.fromkeys(__import__("re").findall(r"(?<!\d)\d{6}(?!\d)", WL_EXTRA.read_text(encoding="utf-8"))) if c not in codes]
        if extra:
            print(f"sync_watchlist: 手动加录盯盘 {extra}")
            codes += extra
    old = WL.read_text(encoding="utf-8").strip() if WL.exists() else ""
    new = ",".join(codes)
    if old == new:
        print(f"sync_watchlist: 持仓(快照 {rs['from']})和 watchlist.txt 一致, 不改")
        return 0
    print(f"sync_watchlist: {old or '(空)'} → {new}(快照 {rs['from']})")
    if not a.dry:
        WL.write_text(new + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
