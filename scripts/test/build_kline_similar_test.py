# -*- coding: utf-8 -*-
"""build_kline_similar_test.py — 断言同题材 peers + 单票相似 K 线(零 token)

跑法: scripts/.venv/Scripts/python.exe -X utf8 scripts/test/build_kline_similar_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "tools" / "research"), str(ROOT / "scripts" / "engine" / "decide")]
import build_kline_similar as B  # noqa: E402


def main():
    # 11/06 603381 = 光伏+铝, 同题材应 ≥2 只
    peers = B.peers_of("603381", "2026-11-06")
    assert len(peers) >= 2, peers
    assert "002578" in peers, peers
    # 10/23 没有 mood, peers 为空但不崩
    assert B.peers_of("603381", "2026-10-23") == []
    # 单票历史相似: 002141 10/23 有 77 天路径
    hist = B.load_paths({"002141"}, "2026-10-23")
    r = B.one("002141", "2026-10-23", "10:00", hist.get("002141") or [], {}, 10)
    assert "err" not in r, r
    assert r["样本"] >= 50 and r["K"] == 10, r
    assert r["之后最高"]["中位"] is not None and r["之后最低"]["中位"] is not None
    # peer 历史的候选能进来(用自己当 peer 会被跳过)
    print(f"[build_kline_similar_test] OK  peers={peers}  002141样本={r['样本']}")


if __name__ == "__main__":
    main()
