# -*- coding: utf-8 -*-
"""md/sync_holdings_md.py — 把当天收盘持仓的股票名补进当天 md 的「## 复盘 / ### 复盘持仓」(10/28 晚用户令; 零 token)

来源: scripts/dfcf/snapshots/<D>_成交_*.txt 的「持仓(收盘):」行(没有就读券商持仓原表: 序 代码 名称 持仓数量 …, 数量 > 0)
写法: 每只一行 `#### <股票名> | ` + 空行(和用户手写同格式; Java inheritHoldingsFromPrevious 认这个格式);
      只补缺的, 用户已写的(含多写的)一律不动不删; **只写名字, 不写数量 / 金额**(隐私立法: md 进 git)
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


def held_names(D):
    """→ [(股票名, 市值 or 0)]，按市值从大到小；没快照 → None。市值取不到就 0（保持原顺序）。"""
    fs = sorted(SNAP.glob(f"{D}_成交_*.txt"))
    if not fs:
        return None
    t = fs[-1].read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^持仓\(收盘\)[:：](.*)$", t, re.M)
    out = []
    if m:
        # 该行只有 名称 代码 数量 成本，没有市值 → 按原顺序
        for part in m.group(1).split(";"):
            g = re.match(r"\s*(\S+)\s+(\d{6})\s+(\d+)\s+成本", part)
            if g and int(g.group(3)) > 0 and g.group(2) not in SKIP:
                out.append((g.group(1), 0))
        return out
    # 券商持仓原表: 序 代码 名称 持仓数量 可用数量 成本价 最新价 持仓盈亏比例 持仓盈亏 当日盈亏比例 当日盈亏 买入均价 个股仓位 最新市值 …
    for l in t.splitlines():
        w = l.split()
        if len(w) >= 5 and w[0].isdigit() and len(w[0]) <= 3 and re.fullmatch(r"\d{6}", w[1]) and w[3].isdigit() and int(w[3]) > 0 and w[1] not in SKIP:
            value = 0.0
            if len(w) >= 14:
                try:
                    value = float(w[13].replace("%", ""))
                except ValueError:
                    value = 0.0
            out.append((w[2], value))
    # 市值从大到小；市值相同保持原表顺序
    out.sort(key=lambda x: (-x[1]))
    return out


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

    known = [n for n, _ in entries]                       # 快照里市值从大到小
    unknown = [n for n in order if n not in segments_known(segments, known)]  # 用户多写的保留，放后面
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


def segments_known(segments, known):
    return set(known) & set(segments)


if __name__ == "__main__":
    sys.exit(main())
