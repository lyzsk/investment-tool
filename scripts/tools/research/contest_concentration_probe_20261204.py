# -*- coding: utf-8 -*-
"""contest_concentration_probe_20261204.py — T-1 比赛高手集中持股 → T日买入（零 token）。

每个交易日 D：读取各账本在 D 之前最近一份 position_snap，统计每只正股的持有账本数 n_ledger、合计仓位 sum_pct。
T 日 09:41–10:00 涨幅[-5%,+3%] 第一根分钟 open 买，T+1 09:30–09:40:59 卖。
控制变量：集中持股 >=2 / >=3 / >=5 个账本；空仓日 vs 全期。只读业务库。
"""
import json
import statistics as ST
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/tools/research"))
sys.path.insert(0, str(ROOT / "scripts/paperline/tools"))
import signal_granularity_replay as R  # noqa: E402
import regime_fill_probe_20261203 as RP  # noqa: E402
import manual_backfill as MB  # noqa: E402

END = "2026-12-03"
V3_EMPTY = ["2026-10-26", "2026-10-28", "2026-10-29", "2026-11-03", "2026-11-06", "2026-11-12",
            "2026-11-13", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-25", "2026-11-27"]


def main():
    XEND = END
    days = RP.day_dirs("2026-09-01", END)
    ds = [d for d in days if "2026-10-26" <= d <= END]
    con = MB.db()
    cur = con.cursor()
    cur.execute("use investment_tool")
    cur.execute("select distinct ledger from tzzb_record where record_type='position_snap' and is_deleted=0")
    ledgers = [r[0] for r in cur.fetchall()]
    print("ledgers", len(ledgers), flush=True)
    daily = {}
    for D in ds:
        agg = {}
        for ld in ledgers:
            cur.execute("select max(record_time) from tzzb_record where record_type='position_snap' and is_deleted=0 and ledger=%s and record_time<%s", (ld, D))
            ts = cur.fetchone()[0]
            if not ts:
                continue
            cur.execute("select stock_code, payload_json from tzzb_record where record_type='position_snap' and is_deleted=0 and ledger=%s and record_time=%s", (ld, ts))
            for code, pj in cur.fetchall():
                code = str(code or "")
                if len(code) != 6 or code[0] not in "036" or code.startswith(("688", "689", "8", "4", "920")):
                    continue
                try:
                    pp = float((json.loads(pj or "{}") or {}).get("position_percent") or 0)
                except ValueError:
                    pp = 0
                if pp <= 0:
                    continue
                a = agg.setdefault(code, {"n": 0, "sum_pct": 0.0, "ledgers": []})
                a["n"] += 1
                a["sum_pct"] += pp
                a["ledgers"].append(ld)
        daily[D] = agg
        print(D, "集中票", len(agg), "n>=2", sum(1 for x in agg.values() if x['n'] >= 2), flush=True)
    # 为次日分钟退出准备：按日一次加载
    all_rows = []
    for i, D in enumerate(ds):
        if i + 1 >= len(ds):
            continue
        N = ds[i + 1]
        mnD = RP.load_minute(D)
        mnN = RP.load_minute(N)
        kdD = RP.load_day(D)
        for c, a in daily[D].items():
            bars = mnD.get(c) or {}
            pc = float((kdD.get(c) or {}).get("preClose") or 0)
            if pc <= 0:
                continue
            ent = None
            for hm in sorted(bars):
                if "09:41" <= hm <= "10:00":
                    pct = (float(bars[hm]["close"]) / pc - 1) * 100
                    if -5 <= pct <= 3:
                        ent = float(bars[hm]["open"])
                        break
            if not ent:
                continue
            ex = RP.exit_with(mnN, c, ent)
            if not ex:
                continue
            ret = (ex["sell"] * (1 - R.FEE) / (ent * (1 + R.FEE)) - 1) * 100
            all_rows.append({"D": D, "code": c, **a, "ret": ret, "why": ex["why"]})
    for th in (2, 3, 5):
        sub = [r for r in all_rows if r["n"] >= th]
        for label, ss in (("全期", sub), ("空仓日", [r for r in sub if r["D"] in V3_EMPTY])):
            if not ss:
                print(th, label, "n=0")
                continue
            rr = [r["ret"] for r in ss]
            print(f"n>={th} {label}: n={len(rr)} 胜{sum(x > 0 for x in rr) / len(rr) * 100:.1f}% "
                  f"均{ST.fmean(rr):+.2f}% 中位{ST.median(rr):+.2f}% 最差{min(rr):+.1f}%", flush=True)
    # 空仓日每日 top
    for D in V3_EMPTY:
        cand = sorted((r for r in all_rows if r["D"] == D), key=lambda x: (-x["n"], -x["sum_pct"]))
        print("空仓日", D, [(r["code"], r["n"], round(r["sum_pct"], 2), round(r["ret"], 1)) for r in cand[:5]], flush=True)
    (ROOT / "results/live/contest_concentration_probe_20261204.json").write_text(json.dumps(all_rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
