# -*- coding: utf-8 -*-
"""按需决策检索：必要数据代码强制查询并留痕；额外数据只走 ./q，不设固定KB上限。"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
Q = ROOT / "scripts" / "paperline" / "q.py"
PY = ROOT / "scripts" / ".venv" / "Scripts" / "python.exe"
PYTHON = PY if PY.exists() else Path(sys.executable)


def required_queries(skill, code, name, day, at, pattern="普通", price=None):
    queries = [
        ("levels", "关键价位与退出路径", ["levels", code, day, str(price) if price else "-", at]),
        ("peers", "同题材/同逻辑/梯队拓扑", ["peers", code, day]),
        ("themeof", "个股题材及生命周期", ["themeof", name or code, day]),
        ("cases", "指定导师同票正负案例", ["cases", skill, code, day]),
        ("events", "当日事件与关联", ["events", code, day]),
        ("pattern", "近期形态与后续分布", ["pattern", code, day, "10"]),
        ("signals", "本票今日信号索引(明细可再查)", ["signals", code, day, at]),
    ]
    if code.startswith(("11", "12")):
        queries += [("cbpath", "转债自身历史路径", ["cbpath", code, day, "10"]),
                    ("similar", "转债相似日与退出分布", ["similar", code, day])]
    if pattern in ("趋势", "转强候选", "普通"):
        queries += [("themetop", "市场题材总览(非只连板)", ["themetop", day])]
    return [{"id": qid, "why": why, "args": args, "required": True} for qid, why, args in queries]


def deferred_queries(code, day):
    """慢版必查的重计算；不阻塞 fast，也不因超时伪称无数据。"""
    return [] if code.startswith(("11", "12")) else [{"id": "window", "why": "股票相似窗口(含趋势中军)",
                                                     "args": ["window", code, day, "stock", "10"], "required": True, "stage": "slow"}]


def run_query(q, timeout=None):
    cmd = [str(PYTHON), "-X", "utf8", str(Q), *q["args"]]
    timeout = timeout or (120 if q["id"] in ("window", "wminute") else 45)
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = p.stdout.decode("utf-8", "replace")
        err = p.stderr.decode("utf-8", "replace")
        ok = p.returncode == 0 and bool(text.strip()) and not text.lstrip().startswith('{"err"')
        return {"ok": ok, "text": text, "error": "" if ok else (err or text or f"rc={p.returncode}")}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "text": "", "error": f"{type(e).__name__}: {e}"}


def retrieve(skill, code, name, day, at, pattern="普通", query_runner=run_query, price=None):
    rows, missing = [], []
    for q in required_queries(skill, code, name, day, at, pattern, price=price):
        r = query_runner(q)
        text = r["text"]
        row = {**q, "ok": r["ok"], "bytes": len(text.encode("utf-8")), "sha1": hashlib.sha1(text.encode("utf-8")).hexdigest(),
               "text": text, "error": r["error"]}
        rows.append(row)
        if not r["ok"]:
            missing.append({"query": q["id"], "why": q["why"], "error": r["error"]})
    return {"required": rows, "missing": missing, "deferred": deferred_queries(code, day),
            "bytes": sum(r["bytes"] for r in rows),
            "policy": "pack 只放决策必需的聚合证据；逐条席位历史/窗口/分时/全量事件不硬塞，模型用 ./q 按需查",
            "on_demand": [
                {"cmd": f"./q like <事件id>", "why": "某条龙虎榜/事件的历史同标签结果分布"},
                {"cmd": f"./q window {code} {day} stock 10", "why": "相似窗口与后续路径"},
                {"cmd": f"./q wminute {code} {day}", "why": "分钟级窗口(需要时)"},
                {"cmd": f"./q events {code} {day}", "why": "当日事件本体与关联"},
                {"cmd": f"./q signals {code} {day} {at} S1,S7", "why": "本票指定类型/时段的信号明细"},
                {"cmd": f"./q signals market {day} {at}", "why": "全市场信号按类型聚合(不塞全文)"},
                {"cmd": f"./q themes {day} {at}", "why": "任意时点的涨停题材热度(精确标签+拆分概念)"},
                {"cmd": f"./q flow {day} {at}", "why": "任意时点的行业/概念板块资金流"},
                {"cmd": f"./q midday {day} {at}", "why": "午评/午间涨停分析全文(md, 按 CLS 发布时间)"},
                {"cmd": './q sql "select ..."', "why": "只读 SQL，自动 LIMIT 200"},
            ],
            "coverage": {"required": len(rows), "ok": len(rows) - len(missing), "missing": len(missing)}}


def retrieve_deferred(pack, query_runner=run_query):
    """slow 阶段补重计算，结果仍带 ok/error；缺失败只写 missing_slow。"""
    retrieval = pack["retrieval"]
    for q in retrieval.get("deferred") or []:
        if any(x["id"] == q["id"] for x in retrieval["required"]):
            continue
        r = query_runner(q)
        text = r["text"]
        retrieval["required"].append({**q, "ok": r["ok"], "bytes": len(text.encode("utf-8")), "sha1": hashlib.sha1(text.encode("utf-8")).hexdigest(),
                                      "text": text, "error": r["error"]})
        if not r["ok"]:
            retrieval.setdefault("missing_slow", []).append({"query": q["id"], "why": q["why"], "error": r["error"]})
    return retrieval


def focus01(text, code):
    """保留01市场/盘口事实，但候选表只留当前标的；其他股票由peers等命名查询按需展开。"""
    lines, out, in_pool = text.splitlines(), [], False
    for line in lines:
        if line.startswith("## 候选池"):
            in_pool = True
            out.append(line)
            continue
        if in_pool and line.startswith("## "):
            in_pool = False
        if in_pool:
            if line.startswith("| 行 |") or line.startswith("|---") or re_match_code(line, code):
                out.append(line)
            continue
        if line.startswith("## 上一版") or line.startswith("## 今日事实包"):
            break
        out.append(line)
    return "\n".join(out)


def re_match_code(line, code):
    return line.startswith("|") and f"| {code} |" in line
