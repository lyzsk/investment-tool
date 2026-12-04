# -*- coding: utf-8 -*-
"""services/market — 行情业务域（采集/计算/查询）。实现暂调旧脚本，路径由 engine.runner 统一。"""
from engine.runner import run


def collect(dataset, date=None, source=None, **kw):
    d = {"date": date, "source": source, **kw}
    if dataset == "kline_day":
        return run("node", "scripts/services/market/internal/collect_daily.mjs", ["--expect", date] if date else [])
    if dataset == "kline_minute":
        return run("python", "scripts/services/market/internal/collect_minute.py", ["--date", date] if date else [])
    if dataset == "order_book":
        return run("python", "scripts/services/market/internal/collect_book.py", ["--ensure"])
    if dataset == "open15":
        return run("python", "scripts/services/market/internal/collect_open15.py", ["--date", date] if date else [])
    if dataset == "mood":
        return run("python", "scripts/services/market/internal/collect_mood.py", ["--date", date] if date else [])
    if dataset == "panel":
        return run("python", "scripts/services/market/internal/collect_panel.py", ["--date", date] if date else [])
    if dataset == "global":
        return run("python", "scripts/services/market/internal/collect_global.py", ["--force"] if kw.get("force") else [])
    return {"ok": False, "error": f"market.collect 未支持 dataset={dataset}"}


def scan(out=None, date=None, top=30, asof=None, **kw):
    """盘中/盘后市场六榜（原 scripts/scan.mjs；11/7 迁入 services 后补注册）。"""
    import datetime as _dt
    day = date or _dt.date.today().isoformat()
    out = out or f"results/_live/{day}/scan"
    args = ["--out", out, "--top", str(top)]
    if date:
        args += ["--date", str(date).replace("-", "")]
    if asof:
        args += ["--asof", str(asof).replace("-", "")]
    return run("node", "scripts/services/market/internal/market_scan.mjs", args)


def rotation(action="digest", days=40, asof=None, code=None, **kw):
    """板块轮动（原 scripts/rotation.mjs）：digest 当前轮动 / matrix 重算矩阵 / backfill 回填 / belong 个股归属。"""
    args = []
    if action == "backfill":
        args = ["--backfill", "--days", str(days)]
    elif action == "matrix":
        args = ["--matrix"]
    elif action == "belong":
        if not code:
            return {"ok": False, "error": "rotation action=belong 需要 code"}
        args = ["--belong", str(code)]
    else:
        args = ["--digest"]
        if asof:
            args += ["--asof", str(asof)]
    return run("node", "scripts/services/market/rotation/rotation.mjs", args)


def situation_match(query=None, date=None, top=5, **kw):
    """market-skill 规则按情境倒序检索 top-k（零 token，只读 rules.md + md 历史；11/11 用户批）。"""
    import json as _json
    if query is None:
        return {"ok": False, "error": "situation_match 需要 query"}
    if not isinstance(query, str):
        query = _json.dumps(query, ensure_ascii=False)
    args = ["--query", query, "--top", str(top)]
    if date:
        args += ["--date", str(date)]
    return run("python", "scripts/services/market/internal/situation_match.py", args)


def knowledge(query=None, top=3, families=None, **kw):
    """market-skill 统一语义层（M/KD/KS/U）按情境检索；零 token，只读。"""
    import json as _json
    if query is None:
        return {"ok": False, "error": "knowledge 需要 query"}
    if not isinstance(query, str):
        query = _json.dumps(query, ensure_ascii=False)
    args = ["--query", query, "--top", str(top)]
    if families:
        args += ["--families", str(families)]
    return run("python", "scripts/services/market/internal/market_knowledge.py", args)


def knowledge_build(**kw):
    """重建 market-skill 统一语义层 JSONL（零 token）。"""
    return run("python", "scripts/services/market/internal/market_knowledge.py", ["--build"])


def compute(feature, date=None, **kw):
    if feature == "regime":
        # 11/7: 规则版 baseline 继续产出（兼容旧统计），状态向量是新的主输出。
        base = run("python", "scripts/services/market/internal/regime_day.py", ["--since", kw.get("since", "2024-06-01")])
        out = run("python", "scripts/services/market/internal/regime_state.py", ["--since", kw.get("since", "2024-06-01")])
        out["baseline"] = {k: base.get(k) for k in ("ok", "exit", "stdout", "stderr")}
        out["ok"] = bool(out.get("ok")) and bool(base.get("ok"))
        return out
    if feature == "topology":
        return run("python", "scripts/services/market/internal/topology.py")
    if feature == "auction_pattern":
        # 竞价 gap 分档后的当日/次日分布；数据底座只读计算，不写业务库。
        return run("python", "scripts/services/market/internal/auction_pattern.py", ["--build"])
    if feature == "factors":
        return run("python", "scripts/services/market/internal/refresh_factors.py", ["--date", date] if date else [])
    if feature == "indicators":
        return run("python", "scripts/services/market/quotes/indicators_db.py", ["--date", date] if date else [])
    if feature == "theme_tree":
        return run("python", "scripts/ontology/knowledge/theme_tree.py", ["--build", "--date", date] if date else ["--build"])
    return {"ok": False, "error": f"market.compute 未支持 feature={feature}"}
