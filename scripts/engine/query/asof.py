# -*- coding: utf-8 -*-
"""engine/query/asof.py — as-of 可见性统一入口（11/7 架构层；零 token）

规则见 scripts/utils/lib/available_at.py：查询只允许用 available_at <= as_of 的数据；
样本的次日结果必须 next.date < 查询日才可见。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import available_at as AV  # noqa: E402


def visible(available_at, as_of):
    return str(available_at or "") <= str(as_of or "")


def sample_visible(sample, as_of_day):
    return AV.sample_visible(sample, as_of_day)


def filter_jsonl(path, as_of, key="available_at"):
    rows = []
    for line in Path(path).open(encoding="utf-8", errors="replace"):
        if not line.strip():
            continue
        r = json.loads(line)
        if visible(r.get(key), as_of):
            rows.append(r)
    return rows
