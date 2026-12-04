# -*- coding: utf-8 -*-
"""review_mentions_pool.py — 每日复盘提到的票 → 采集池「复盘提到自动」区块（零 token）

用户 11/11 令: 每天复盘提到的票自动加入采集池; 由盘中转化机制(pool_score)判断进不进盯盘池。
本脚本只写采集池, 不写盯盘池; 该区块在 collect_book.py 里是非身份票(T3 候选), 不占手动 T1,
也不进 signals.extra_codes 的「你点名」身份。

用法:
  python review_mentions_pool.py --text "今天...芒果超媒...文投控股..."
  python review_mentions_pool.py --file C:/Users/admin/Downloads/review_2026-11-11.txt --date 2026-11-11
  python review_mentions_pool.py --date 2026-11-11          # 解析当日 md 的「## 复盘」段
  [--dry] [--pool scripts/config/collect_book_extra.txt]

名→代码:
  1) 行情库 security_master（股票）
  2) downloads/quotes/cb/meta 最新转债列表（转债名称/代码）
  3) 当日 md 的 名称 <br>代码 / 名称 代码 对（兜底）
  4) 小别名表（常见错字: 盛通能源→胜通能源、澳士转债→奥士转债）
只匹配完整名称/6 位代码, 不把“光伏/机器人/玄学”等题材词当票。
"""
import argparse
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SYS = ROOT / "scripts"
sys.path[:0] = [str(SYS / "services" / "document" / "bilibili_backfill"), str(SYS / "utils" / "lib")]
POOL = ROOT / "scripts" / "config" / "collect_book_extra.txt"
MARK_B, MARK_E = "# >>> 复盘提到自动", "# <<< 复盘提到自动"
ALIAS = {"盛通能源": "001331", "澳士转债": "127117", "奥士转债": "127117"}
GENERIC = {"机器人", "食品", "能源", "光伏", "商业航天", "玄学", "AI应用", "物理AI", "消费", "半导体",
           "算力", "CPO", "PCB", "短剧", "冰雪", "深海科技", "海洋经济", "特高压", "固态电池", "锂电池",
           "超硬材料", "商业百货", "转债", "正股", "龙头", "妖债", "老妖", "新妖"}
STOCK_PREFIX = ("000", "001", "002", "003", "300", "301", "600", "601", "603", "605", "688", "920")


def _ok_code(code):
    return code.startswith(STOCK_PREFIX) or code.startswith(("11", "12"))


def _stock_map():
    out = {}
    try:
        import manual_backfill as mb
        c = mb.db().cursor()
        c.execute("select code, name from investment_market.security_master where code regexp '^[0-9]{6}$'")
        for code, name in c.fetchall():
            code = str(code)
            name = (name or "").strip()
            if name and re.fullmatch(r"\d{6}", code) and _ok_code(code):
                out[name] = code
    except Exception:  # noqa: BLE001
        pass
    return out


def _cb_map():
    out = {}
    fs = sorted(glob.glob(str(ROOT / "downloads" / "quotes" / "cb" / "meta" / "RPT_BOND_CB_LIST_all_*.json")))
    if not fs:
        return out
    try:
        m = json.loads(Path(fs[-1]).read_text(encoding="utf-8"))
        rows = m if isinstance(m, list) else ((m.get("result") or {}).get("data") or m.get("data") or [])
        for r in rows:
            code = str(r.get("SECURITY_CODE") or "")
            name = str(r.get("SECURITY_NAME_ABBR") or "").strip()
            if re.fullmatch(r"\d{6}", code) and name and _ok_code(code):
                out[name] = code
    except Exception:  # noqa: BLE001
        pass
    return out


def _md_map(D):
    out = {}
    for p in sorted((ROOT / "md").glob(f"*/{D}.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        for name, code in re.findall(r"([\u4e00-\u9fa5A-Za-z0-9 ]{2,12}?)\s*(?:<br>|\s)\s*(\d{6})", text):
            name = name.strip()
            if name and re.fullmatch(r"\d{6}", code):
                out.setdefault(name, code)
    return out


def build_map(D=None):
    m = {}
    m.update(_cb_map())
    m.update(_stock_map())
    if D:
        for k, v in _md_map(D).items():
            m.setdefault(k, v)
    m.update(ALIAS)
    return m


def extract(text, D=None):
    m = build_map(D)
    hits = {}
    # 6 位代码直接认（只认股票/转债, 排除 ETF）
    for code in re.findall(r"(?<!\d)(\d{6})(?!\d)", text):
        if _ok_code(code):
            hits.setdefault(code, m.get(code, code))
    # 全名匹配: 长名优先, 避免“上海电影/上海九百”互相覆盖；2 字名只走别名表
    for name in sorted(m, key=len, reverse=True):
        if not name or name in GENERIC or (len(name) < 3 and name not in ALIAS):
            continue
        if name in text:
            code = m[name]
            if code not in hits or len(name) > len(hits[code]):
                hits[code] = name
    return hits


def md_review_text(D):
    for p in sorted((ROOT / "md").glob(f"*/{D}.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"(?ms)^## 复盘\b(.*?)(?=^## |\Z)", text)
        if m:
            return m.group(1)
    return ""


def write_section(pool, hits, D, dry=False):
    text = pool.read_text(encoding="utf-8")
    lines = [f"{code}  # {name}" for code, name in sorted(hits.items())]
    block = f"{MARK_B}({D}; review_mentions_pool.py 生成, 别手改)\n" + "\n".join(lines) + f"\n{MARK_E}\n"
    pat = re.compile(re.escape(MARK_B) + r".*?" + re.escape(MARK_E) + r"\n", re.S)
    if pat.search(text):
        new = pat.sub(block, text, count=1)
    else:
        anchor = "# >>> watch_seed 自动"
        new = text.replace(anchor, block + anchor, 1) if anchor in text else text.rstrip("\n") + "\n" + block
    if not dry and new != text:
        pool.write_text(new, encoding="utf-8")
    return block, new != text


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--date", default=None)
    ap.add_argument("--pool", default=str(POOL))
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    text = a.text
    if a.file:
        text = Path(a.file).read_text(encoding="utf-8", errors="replace")
    if not text and a.date:
        text = md_review_text(a.date)
    if not text.strip():
        print(json.dumps({"ok": False, "error": "没有输入文本（--text/--file/--date）"}, ensure_ascii=False))
        return 2
    hits = extract(text, a.date)
    D = a.date or "today"
    block, changed = write_section(Path(a.pool), hits, D, a.dry)
    print(json.dumps({"ok": True, "date": D, "n": len(hits), "codes": sorted(hits), "changed": changed,
                      "dry": a.dry}, ensure_ascii=False))
    if a.dry:
        print(block)
    return 0


if __name__ == "__main__":
    sys.exit(main())
