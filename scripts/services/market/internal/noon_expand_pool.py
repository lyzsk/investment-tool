# -*- coding: utf-8 -*-
"""noon_expand_pool.py — 盘中动态扩池: 涨停分析 → 拓扑邻居 → 自动进采集池(11/4 用户批)

为什么: 采集池盘前静态定一次, 盘中新题材/强票的拓扑邻居进不来 → 芒果超媒/冰雪经济/通富微电漏掉。
本脚本: 读当日 md 午间/全天涨停分析 → 提取涨停票 → topology 拉邻居 → 写进采集池自动段,
        collect_book 每 10 分钟刷新即生效, 盘中新题材相关票不再漏。
用法: scripts/.venv/Scripts/python.exe -X utf8 scripts/services/market/internal/noon_expand_pool.py [--date yyyy-MM-dd] [--top 3]
"""
import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
from req_guard import gfetch  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
import topology as TOPO  # noqa: E402

EXTRA = ROOT / "scripts" / "temp" / "collect_book_extra.txt"
BEGIN = "# >>> 盘中拓扑自动(noon_expand_pool.py 生成, 别手改这段)"
END = "# <<< 盘中拓扑自动"


def limit_codes(day):
    """涨停票代码: 优先实时涨停池 up_pool.json(盘中高频, 票一涨停就进), 兜底 md 涨停分析"""
    codes = []
    f = ROOT / "downloads" / "cls_pool" / day / "up_pool.json"
    if f.exists():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            for r in d.get("data") or []:
                c = str(r.get("secu_code") or "")[2:]
                if c.isdigit():
                    codes.append(c)
        except (OSError, ValueError):
            pass
    if codes:
        return list(dict.fromkeys(codes))
    # 兜底: md 涨停分析(午间/全天)
    f = ROOT / "md" / f"{day[:4]}S{(int(day[5:7]) - 1) // 3 + 1}" / f"{day}.md"
    if not f.exists():
        return []
    text = f.read_text(encoding="utf-8")
    for m in re.finditer(r"\|\s*([^|<]+?)\s*<br>\s*(\d{6})\s*\|", text):
        codes.append(m.group(2))
    return list(dict.fromkeys(codes))


def _limit_pct(code):
    """涨停幅度: 北交所 30 / 创业科创 20 / 主板 10（ST 5 暂按 10 处理，宁多不漏）"""
    return 30 if code.startswith(("8", "4", "920")) else 20 if code.startswith(("30", "68")) else 10


def _em_gainers(n, min_pct):
    import urllib.request
    fs = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
    url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=%d&po=1&np=1&fltt=2&invt=2&fid=f3"
           "&fs=%s&fields=f2,f3,f12,f14" % (n, urllib.parse.quote(fs, safe=":+,;")))
    out = {}
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
    d = gfetch(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}, timeout=15).json()
    for r in (d.get("data") or {}).get("diff") or []:
        code, pct = str(r.get("f12") or ""), r.get("f3")
        if not code.isdigit() or pct is None:
            continue
        pct = float(pct)
        if min_pct <= pct < _limit_pct(code) - 0.5:   # 涨幅达标且未涨停
            out[code] = r.get("f14") or ""
    return out


def _sina_gainers(n, min_pct):
    """备源(11/5): 新浪全A涨幅榜；东财 clist 早盘常 socket hang up（10/32~11/05 每天 08:0x 连败 3 次就熔断 30 分钟），
    新浪同一时段正常。两边都只给前 100，够筛"强但没涨停"的票。"""
    import urllib.request
    u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
         f"?page=1&num={n}&sort=changepercent&asc=0&node=hs_a")
    out = {}
    r = gfetch(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    for x in json.loads(r.text()):
        code, pct = str(x.get("code") or ""), x.get("changepercent")
        if not code.isdigit() or pct is None:
            continue
        pct = float(pct)
        if min_pct <= pct < _limit_pct(code) - 0.5:
            out[code] = x.get("name") or ""
    return out


def top_gainers(n=100, min_pct=3.0):
    """全市场涨幅榜前 N(排除涨停) —— 捕获"强题材里没涨停但涨幅够"的票(11/4 用户批: 芒果超媒/冰轮环境这类)
    东财 clist 主源 → 失败/空 切新浪（11/5: 早盘 clist 连败是常态，不再让整段空返回）"""
    for fn, nm in ((_em_gainers, "em"), (_sina_gainers, "sina")):
        try:
            out = fn(n, min_pct)
            if out:
                return out
            print(f"[top_gainers] {nm} 空返回，切备源", file=sys.stderr)
        except Exception as e:   # noqa: BLE001
            print(f"[top_gainers] {nm} 失败 {repr(e)[:100]}，切备源", file=sys.stderr)
    return {}


def expand(day, top=10):
    zt = limit_codes(day)
    neighbors = {}
    for c in zt:
        try:
            r = TOPO.load(c, day, strict=True) or {}
        except Exception:   # noqa: BLE001
            continue
        for x in (r.get("nb") or [])[:top]:
            neighbors[x["c"]] = x["n"]
    # 涨停票本身 + 邻居 + 全市场涨幅榜(未涨停但强势)
    gainers = top_gainers()
    out = dict.fromkeys(zt + list(neighbors) + list(gainers))
    return {c: neighbors.get(c) or gainers.get(c, "") for c in out}, len(zt), len(gainers)


def write_pool(codes, day):
    if not EXTRA.exists():
        return
    lines = EXTRA.read_text(encoding="utf-8").splitlines()
    out, skip = [], False
    for l in lines:
        if l.startswith("# >>> 盘中拓扑自动"):
            skip = True
            continue
        if l.startswith("# <<< 盘中拓扑自动"):
            skip = False
            continue
        if not skip:
            out.append(l)
    block = [BEGIN, " ".join(sorted(codes)) + f"  # {day} 涨停分析拓扑邻居(盘中动态)", END]
    out += block
    EXTRA.write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args()
    codes, n_zt, n_gn = expand(a.date, a.top)
    if not codes:
        print(f"{a.date} 涨停分析无票, 不扩池")
        return
    write_pool(list(codes), a.date)
    print(f"{a.date}: 涨停 {n_zt} 只 + 拓扑邻居 + 涨幅榜未涨停 {n_gn} 只 → 共 {len(codes)} 只写入采集池自动段")


if __name__ == "__main__":
    main()
