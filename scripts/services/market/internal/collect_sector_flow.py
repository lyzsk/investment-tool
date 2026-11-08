# -*- coding: utf-8 -*-
"""collect_sector_flow.py — 行业/概念板块资金流（11/7 P0+ 用户问：任意时点“资金净流入的板块概念”）

源: 东财 push2 clist（行业 fs=m:90+t:2、概念 fs=m:90+t:3），一次拉 100 个板块按主力净流入降序。
字段: f12 代码 / f14 名称 / f2 现价 / f3 涨跌% / f62 主力净流入(元) / f184 主力净占比% /
      f66 超大单净流入 / f72 大单净流入 / f78 中单净流入 / f84 小单净流入。
节奏: 每 5 分钟一次(2 个请求, 间隔 1~2 秒抖动)；**所有请求走 scripts/utils/lib/req_guard**：
      东财 clist 用历史实测窗口(12次/5min/日600、连败熔断)、新浪用 sina 源配置；封禁/熔断时不发请求，直接切备源。
      东财=主力净额；新浪备源=MoneyFlow netamount(净流入)，不同源不直接比。
产物: downloads/market/<日>/sector_flow.jsonl, 每行一个快照 {t, ts, kind, src, items:[...]}。
说明: 板块资金流是“板块内所有个股主力净额汇总”，不等于某只票的主力；只作板块强弱/题材持续性参考。
用法: python collect_sector_flow.py --once | --snap [--date D] | --show [--date D] [HH:MM]
"""
import argparse
import datetime as dt
import json
import random
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
from req_guard import gfetch  # noqa: E402

MKT = ROOT / "downloads" / "market"
STEP_MIN = 5
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
     "Referer": "https://quote.eastmoney.com/"}
KINDS = (("industry", "m:90+t:2"), ("concept", "m:90+t:3"))
_LAST = {}


def _get(fs, pz=100, tries=2):
    url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=%d&po=1&np=1&fltt=2&invt=2&fid=f62"
           "&fs=%s&fields=f12,f14,f2,f3,f62,f184,f66,f72,f78,f84" % (pz, fs))
    last = None
    for i in range(tries):
        try:
            d = gfetch(url, source="em_clist", headers=H, timeout=8).json()
            if d.get("rc") != 0 or not (d.get("data") or {}).get("diff"):
                raise RuntimeError(f"rc={d.get('rc')} empty")
            return d["data"]["diff"]
        except Exception as e:   # noqa: BLE001
            last = e
            if getattr(e, "code", None) in (403, 429, 456):
                break  # 明确限流/封禁不原地重试，交给熔断和备源
            time.sleep((i + 1) * (1.0 + random.random()))
    raise RuntimeError(f"{fs}: {last!r}"[:200])


def _get_sina(kind, tries=2):
    """新浪 MoneyFlow 板块净流入备源。fenlei=0 行业 / 1 概念；netamount 不是东财主力净额。"""
    fenlei = "0" if kind == "industry" else "1"
    url = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"MoneyFlow.ssl_bkzj_bk?page=1&num=100&sort=netamount&asc=0&fenlei={fenlei}")
    last = None
    for i in range(tries):
        try:
            raw = gfetch(url, source="sina", headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}, timeout=8).text()
            d = json.loads(raw)
            if not isinstance(d, list) or not d:
                raise RuntimeError("sina empty")
            return d
        except Exception as e:   # noqa: BLE001
            last = e
            if getattr(e, "code", None) in (403, 429, 456):
                break
            time.sleep((i + 1) * (1.0 + random.random()))
    raise RuntimeError(f"sina {kind}: {last!r}"[:200])


def snapshot():
    t = dt.datetime.now().strftime("%H:%M:%S")
    ts = dt.datetime.now().isoformat(timespec="seconds")
    out = []
    for kind, fs in KINDS:
        items, src, metric, err = [], "", "", ""
        try:
            raw = _get(fs)
            src, metric = "em_push2", "main_net"
            for r in raw:
                try:
                    items.append({"code": str(r.get("f12") or ""), "name": str(r.get("f14") or ""),
                                  "pct": r.get("f3"), "main_net_in": r.get("f62"), "main_net_pct": r.get("f184"),
                                  "super_net": r.get("f66"), "large_net": r.get("f72"),
                                  "medium_net": r.get("f78"), "small_net": r.get("f84")})
                except Exception:   # noqa: BLE001
                    continue
        except Exception as e:   # noqa: BLE001
            err = f"em: {type(e).__name__}: {e}"[:180]
        if not items:
            try:
                raw = _get_sina(kind)
                src, metric = "sina_moneyflow", "netamount_all"
                for r in raw:
                    try:
                        items.append({"code": str(r.get("category") or ""), "name": str(r.get("name") or ""),
                                      "pct": round(float(r.get("avg_changeratio") or 0) * 100, 2),
                                      "main_net_in": float(r.get("netamount") or 0),
                                      "main_net_pct": round(float(r.get("ratioamount") or 0) * 100, 2),
                                      "inamount": float(r.get("inamount") or 0), "outamount": float(r.get("outamount") or 0)})
                    except (TypeError, ValueError):
                        continue
            except Exception as e:   # noqa: BLE001
                err += f" | sina: {type(e).__name__}: {e}"[:180]
        if items:
            out.append({"t": t, "ts": ts, "kind": kind, "src": src, "metric": metric, "items": items})
        elif err:
            print(f"[sector_flow] {kind} 双源失败: {err}", file=sys.stderr)
        time.sleep(1 + random.random())
    return out


def write(D, docs):
    f = MKT / D / "sector_flow.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        for d in docs:
            fh.write(json.dumps(d, ensure_ascii=False) + "\n")


def rows(D, until=None):
    f = MKT / D / "sector_flow.jsonl"
    if not f.exists():
        return []
    out = []
    for line in f.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if until and str(r.get("t") or "")[:8] > str(until)[:8]:
            continue
        out.append(r)
    return out


def latest(D, at):
    out = {}
    for r in rows(D, at):
        out[str(r.get("kind"))] = r
    return out


def step(D=None):
    """collect_panel 循环里每 60 秒调一次；内部 5 分钟节流。失败只打印，不抛。"""
    D = D or dt.date.today().isoformat()
    now = dt.datetime.now()
    hm = now.strftime("%H:%M")
    if not ("09:31" <= hm <= "15:05"):
        return False  # 09:30 前东财板块资金流还是上一交易日/集合竞价前，不采
    last = _LAST.get(D)
    if last and (now - last).total_seconds() < STEP_MIN * 60 - 10:
        return False
    _LAST[D] = now
    try:
        docs = snapshot()
        if not docs:
            print("[sector_flow] 双源均无数据，本轮不写空快照", file=sys.stderr)
            return False
        write(D, docs)
        print(f"[sector_flow] {D} {docs[0]['t']} " + " / ".join(f"{d['kind']}={len(d['items'])}({d['src']})" for d in docs))
        return True
    except Exception as e:   # noqa: BLE001
        print(f"[sector_flow] 失败 {type(e).__name__}: {e}", file=sys.stderr)
        return False


def _yi(x):
    try:
        return f"{float(x) / 1e8:+.1f}亿"
    except (TypeError, ValueError):
        return "-"


def block(D, at):
    """给 01 的紧凑资金流节；只列净流入/流出前 5，不给全表。"""
    L = latest(D, at)
    if not L:
        return "## 板块资金流(东财)\n(暂无: 09:20 后每 5 分钟采; 盘中缺失=采集未跑或接口失败)"
    out = ["## 板块资金流(东财, 5 分钟一次; 板块内个股主力净额汇总, 不等于个股主力)"]
    for kind, label in (("industry", "行业"), ("concept", "概念")):
        r = L.get(kind) or {}
        items = r.get("items") or []
        if not items:
            continue
        inflow = sorted(items, key=lambda x: -(x.get("main_net_in") or 0))[:5]
        outflow = sorted(items, key=lambda x: (x.get("main_net_in") or 0))[:5]
        out.append(f"- {label}净流入前5({r.get('t')}): " + " / ".join(
            f"{x.get('name')} {_yi(x.get('main_net_in'))}(涨跌{x.get('pct')}%)" for x in inflow))
        out.append(f"- {label}净流出前5: " + " / ".join(
            f"{x.get('name')} {_yi(x.get('main_net_in'))}(涨跌{x.get('pct')}%)" for x in outflow))
    out.append(f"- 数据源: downloads/market/{D}/sector_flow.jsonl; 只作板块强弱参考, 不替代个股资金/龙虎榜")
    return "\n".join(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--snap", action="store_true")
    ap.add_argument("--show", nargs="+")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    a = ap.parse_args()
    if a.once or a.snap:
        docs = snapshot()
        print(json.dumps(docs, ensure_ascii=False)[:1500])
        if a.snap:
            write(a.date, docs)
    elif a.show:
        print(block(a.show[0], (a.show[1] + ":59")[:8] if len(a.show) > 1 else "15:10:00"))
    else:
        print(__doc__)
