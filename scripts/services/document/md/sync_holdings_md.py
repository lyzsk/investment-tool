# -*- coding: utf-8 -*-
"""md/sync_holdings_md.py — 把当天收盘持仓的股票名补进当天 md 的「## 复盘 / ### 复盘持仓」(10/28 晚用户令; 零 token)

来源: scripts/dfcf/snapshots/<D>_成交_*.txt 的持仓表
  - 新格式（2026-11-09 起）: `=== 持仓 ===` / `=== 持仓（日终） ===`，表头含 代码/名称/持仓/市值；
  - 旧格式: `持仓(收盘):` 行 或 券商原表 `序 代码 名称 持仓数量 … 最新市值`。
写法: 每只一行 `#### <股票名> | ` + 空行(和用户手写同格式; Java inheritHoldingsFromPrevious 认这个格式);
      只补缺的, 用户已写的(含多写的)一律不动不删; **只写名字, 不写数量 / 金额**(隐私立法: md 进 git);
      排序按持仓市值 ASC（用户 2026-11-11 口径：持仓金额从小到大）。
用法: python sync_holdings_md.py [--date yyyy-MM-dd] [--dry]   出口 0 = 成功或无需改 1 = 没快照 / 没 md / 没「### 复盘持仓」节
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SNAP = ROOT / "scripts" / "dfcf" / "snapshots"
SKIP = ("GC001", "204001", "131810", "SZRQ88")   # 逆回购 = 现金


def _num(s):
    try:
        return float(str(s).replace(",", "").replace("%", ""))
    except (TypeError, ValueError):
        return 0.0


def _table_rows(lines, start):
    """解析 `=== 持仓… ===` 段：按表头找 代码/名称/持仓/市值，不写死列号。
    返回 [(名称, 市值)]；找不到表头/数据返回 []。"""
    j = start + 1
    while j < len(lines) and not lines[j].strip().startswith("==="):
        w = lines[j].split()
        if "代码" in w and "名称" in w:
            idx = {x: k for k, x in enumerate(w)}
            ci = idx.get("代码")
            ni = idx.get("名称")
            qi = idx.get("持仓", idx.get("持仓数量"))
            vi = idx.get("市值", idx.get("最新市值"))
            if None in (ci, ni, qi):
                j += 1
                continue
            out = []
            k = j + 1
            while k < len(lines) and not lines[k].strip().startswith("==="):
                r = lines[k].split()
                if max(ci, ni, qi) < len(r) and re.fullmatch(r"\d{6}", r[ci]):
                    code, name, qty = r[ci], r[ni], _num(r[qi])
                    val = _num(r[vi]) if vi is not None and vi < len(r) else 0.0
                    if qty > 0 and code not in SKIP:
                        out.append((name, val))
                k += 1
            return out
        j += 1
    return []


def held_names(D):
    """→ [(股票名, 市值)]，按市值 ASC；没快照 → None。支持 11/09 起的新持仓表与旧格式。"""
    fs = sorted(SNAP.glob(f"{D}_成交_*.txt"))
    if not fs:
        return None
    t = fs[-1].read_text(encoding="utf-8", errors="replace")
    lines = t.splitlines()
    # 1) 新格式：=== 持仓 === / === 持仓（日终） ===
    for i, l in enumerate(lines):
        if re.match(r"^===\s*持仓", l.strip()):
            rows = _table_rows(lines, i)
            if rows:
                return sorted(rows, key=lambda x: x[1])
    # 2) 旧摘要行：名称 代码 数量 成本 X 收 Y → 市值≈数量×收
    m = re.search(r"^持仓\(收盘\)[:：](.*)$", t, re.M)
    if m:
        out = []
        for part in m.group(1).split(";"):
            g = re.match(r"\s*(\S+)\s+(\d{6})\s+(\d+)\s+成本\s+([\d.]+)\s+收\s+([\d.]+)", part)
            if g and int(g.group(3)) > 0 and g.group(2) not in SKIP:
                out.append((g.group(1), float(g.group(3)) * float(g.group(5))))
        if out:
            return sorted(out, key=lambda x: x[1])
    # 3) 旧券商原表：序 代码 名称 持仓数量 … 最新市值（列号按常见 14 列）
    out = []
    for l in lines:
        w = l.split()
        if len(w) >= 5 and w[0].isdigit() and len(w[0]) <= 3 and re.fullmatch(r"\d{6}", w[1]) and w[3].isdigit() and int(w[3]) > 0 and w[1] not in SKIP:
            val = _num(w[13]) if len(w) >= 14 else 0.0
            out.append((w[2], val))
    return sorted(out, key=lambda x: x[1])


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    entries = held_names(a.date)
    if entries is None:
        print(f"{a.date} 没有成交快照, 跳过")
        return 1
    mds = sorted((ROOT / "md").glob(f"*/{a.date}.md"))
    if not mds:
        print(f"{a.date} 没有 md")
        return 1
    p = mds[-1]
    L = p.read_text(encoding="utf-8").split("\n")
    try:
        i0 = next(i for i, l in enumerate(L) if l.strip() == "### 复盘持仓")
    except StopIteration:
        print(f"{p.name} 没有「### 复盘持仓」节")
        return 1
    i1 = next((i for i in range(i0 + 1, len(L)) if L[i].startswith(("### ", "## "))), len(L))

    # 读出现有每一只的原始段落(标题 + 下面非标题行，直到下一只)，保住用户手写的备注；只重建顺序和补齐缺失名，不删不写数量金额
    segments, order = {}, []
    cur = None
    for l in L[i0 + 1:i1]:
        if l.startswith("#### "):
            name = re.sub(r"\s*\|.*$", "", l[5:]).strip()
            cur = name
            order.append(name)
            segments[name] = [l]
        elif cur is not None and l.strip():
            segments[cur].append(l)

    known, seen = [], set()
    for n, _ in entries:                                  # 快照里市值 ASC；同名只留一次
        if n not in seen:
            known.append(n)
            seen.add(n)
    unknown = [n for n in order if n not in seen]          # 用户多写的保留，放后面
    new_order = known + unknown

    block = []
    for n in new_order:
        if n in segments:
            block += [x for x in segments[n] if x.strip()] + [""]
        else:
            block += [f"#### {n} | ", ""]
    while block and not block[-1].strip():
        block.pop()
    block.append("")

    old = L[i0 + 1:i1]
    if old == block:
        print(f"{p.name} 复盘持仓无变化: {'、'.join(known) or '(空仓)'}")
        return 0
    L[i0 + 1:i1] = block
    if not a.dry:
        p.write_text("\n".join(L), encoding="utf-8")
    print(f"{p.name} 复盘持仓重排/补齐: {'、'.join(new_order) or '(空仓)'}{'(dry)' if a.dry else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
