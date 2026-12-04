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
    # 11/13: live v2 候选池 + 盘中 live 前缀（不再依赖 minute_path[D]）
    codes = B.pool_codes("2026-11-12")
    assert "600715" in codes and "000530" in codes, codes[:20]
    cur = B.live_prefix("600715", "2026-11-12", "10:00")
    assert cur and len(cur[2]) == 240 and cur[1] > 0, cur
    hist2 = B.load_paths({"600715"}, "2026-10-23")
    r2 = B.one("600715", "2026-11-12", "10:00", hist2.get("600715") or [], {}, 10, cur_override=cur)
    assert "err" not in r2 and r2["样本"] >= 20 and r2["K"] == 10, r2
    assert r2["之后最高"]["中位"] is not None
    # peer 历史的候选能进来(用自己当 peer 会被跳过)
    print(f"[build_kline_similar_test] OK  peers={peers}  002141样本={r['样本']}  "
          f"600715 live样本={r2['样本']} 之后最高中位={r2['之后最高']['中位']:+.2f}%")


if __name__ == "__main__":
    main()
