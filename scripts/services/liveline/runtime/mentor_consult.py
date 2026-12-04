# -*- coding: utf-8 -*-
"""按需问 xxx-skill：机械01+指定人格+公共情境；11/5 用户令默认只跑完整版 02→03→04→06（fast 仅 --stage fast 调试），只记录不自动交易。"""
import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "chain"), str(ROOT / "scripts" / "ontology" / "knowledge"), str(Path(__file__).resolve().parent)]
import common as CS  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts" / "paperline"))
import pack as PaperPack  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
from skill_aliases import skill_id  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))  # paper_line/session.py 与 v2/session.py 同名，v2优先
from context_pack import get_context_pack, ContextPending  # noqa: E402
from decision_pack import focus01, retrieve, retrieve_deferred  # noqa: E402
from confidence import assess, clamp  # noqa: E402
from market_state import current as market_current  # noqa: E402
from decision_windows import evaluate as evaluate_windows  # noqa: E402
from freshness import current_book, live02, seconds as clock_seconds  # noqa: E402
import world_snapshot as WS  # noqa: E402
import threads as THREADS  # noqa: E402
from linkage import build as build_linkage  # noqa: E402
from epistemics import candidate  # noqa: E402
from lineage import link_analogs  # noqa: E402
from schema import validate_case, validate_source_manifest  # noqa: E402
from session import V2Session, NO_TOOLS  # noqa: E402
from store import KnowledgeStore  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts" / "dfcf" / "snapshots" / "order-skill"))
import rule_gate as RG  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import claude_call as CC  # noqa: E402
import stage_contracts as SC  # noqa: E402

# 兼容旧导入：fast 的决策 schema；03/04 请直接走 SC.CONTRACTS[stage]
SCHEMA = SC.DECISION_SCHEMA


CONFIG = json.loads((ROOT / "scripts" / "config" / "liveline_consult.json").read_text(encoding="utf-8"))


def stage_for(at):
    for w in CONFIG["windows"]:
        if w["start"] <= at < w["end"]:
            return w["stage"]
    return CONFIG["default_stage"]


def consult_id(day, skill, code, question):
    return hashlib.sha1(f"{day}|{skill}|{code}|{question}".encode("utf-8")).hexdigest()[:16]


def account_start(day, skill=None):
    """用户真实持仓结构；live 线按导师 T−1 收盘仓位等比例缩放(paper v3 同口径)。
    土豆=转债独立账，不缩放；其余 skill 缩放，避免“你 80% vs 导师 46%”导致分支不同。"""
    start = PaperPack.real_start(day)
    if not start:
        return None
    start["positions"] = {c: {**p, "sellable": p["qty"]} for c, p in start["positions"].items()}
    if skill and skill != "buchitudou0" and start["positions"]:
        try:
            sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
            import a_rules as AR
            import official_close as OC
            mp = PaperPack.mentor_pos_pct(skill, day)
            if mp:
                px = {c: float(OC.prev_close(c, day) or p.get("cost") or 0) for c, p in start["positions"].items()}
                val = sum(p["qty"] * px[c] for c, p in start["positions"].items())
                tot = float(start["cash"]) + val
                if val > 0 and tot > 0:
                    k = min(mp[0], 1.0) * tot / val
                    q0 = {c: p["qty"] for c, p in start["positions"].items()}
                    for c, p in start["positions"].items():
                        p["qty"] = int(AR.round_qty(c, p["qty"] * k))
                        p["sellable"] = p["qty"]
                    pos = {c: p for c, p in start["positions"].items() if p["qty"] > 0}
                    target = min(mp[0], 1.0) * tot
                    val2 = sum(p["qty"] * px[c] for c, p in pos.items())
                    # 取整后逐手补回，避免每只向下取整累计少 1~3 个点(paper v3 同口径)
                    while True:
                        cand = []
                        for c, p in pos.items():
                            step = AR.lot_rule(c)["step"]
                            add = step * px[c]
                            if px[c] <= 0 or (k < 1 and p["qty"] + step > q0[c]):
                                continue
                            if val2 + add <= target + 1e-6:
                                cand.append((q0[c] * k * px[c] - p["qty"] * px[c], c, step))
                        if not cand:
                            break
                        _, c, step = max(cand)
                        pos[c]["qty"] += step
                        pos[c]["sellable"] = pos[c]["qty"]
                        val2 += step * px[c]
                    start["positions"] = pos
                    start["cash"] = round(tot - val2, 2)
                    start["scaled"] = {"user_pct": round(val / tot, 4), "mentor_pct": round(mp[0], 4),
                                       "line_pct": round(val2 / tot, 4), "k": round(k, 4), "why": mp[1]}
        except Exception as e:   # noqa: BLE001  缩放失败不拦咨询；保留真实仓位并标错
            start["scaled"] = {"err": repr(e)[:200]}
    return start


def fact01(skill, code, day, at):
    start = account_start(day, skill)
    state = start or {"cash": 0, "positions": {}, "trades": []}
    state["trades"] = []
    strategy = {"codes": [{"code": code, "rules": []}]}
    # 11/7 P0: 候选表现价用 3 秒最新 tick（不是最后一根完整分钟，避免最多 60 秒滞后）；分钟只做形状。
    book = WS.latest_for_symbol(code, day, at)
    quotes = {code: {"p": book.get("p")}} if book and book.get("p") else {}
    text, _, _, _ = CS.build_01(skill, day, at, "按需导师咨询，不执行交易", state, strategy, [], quotes, "", "按需咨询，无挂单", None, live=False)
    # 11/7 P0: 信号索引进 01；明细仍走 ./q signals，不把 signals.jsonl 全文塞进包。
    try:
        sig = WS.signals_block(day, at, code)
    except Exception as e:   # noqa: BLE001
        sig = f"## 今日信号\n(读取失败 {type(e).__name__}: {e})"
    try:
        sig = sig.rstrip() + "\n\n" + WS.market_brief(day, at)
    except Exception as e:   # noqa: BLE001
        sig = sig.rstrip() + f"\n\n## 盘面题材/资金\n(读取失败 {type(e).__name__}: {e})"
    try:
        mid = WS.midday_block(day, at)
        if mid:
            sig = sig.rstrip() + "\n\n" + mid
    except Exception as e:   # noqa: BLE001
        sig = sig.rstrip() + f"\n\n## 午间复盘\n(读取失败 {type(e).__name__}: {e})"
    # focus01 会在「## 上一版 / ## 今日事实包」处截断；信号节插在最早截断点之前，不能被截掉。
    cuts = [i for i in (text.find("\n## 上一版"), text.find("\n## 今日事实包")) if i >= 0]
    if cuts:
        i = min(cuts)
        text = text[:i] + "\n\n" + sig + text[i:]
    else:
        text = text.rstrip() + "\n\n" + sig
    return focus01(text, code)


def _prev_decision(skill, code, day, at):
    """同一 skill/票/日、as_of 之前已经**可读**的最近一条决策。
    11/7 P0 修：原来按 decision_at（完成时刻）查，09:41 的决策 09:45:30 才写完，09:46 也难被当成上一次；
    现在按 recorded_at<=as_of 且 world_at<as_of 查，世界时间与送达时间分开。"""
    try:
        t = THREADS.latest(day, skill, code, at)
        if t:
            return t
    except Exception:   # noqa: BLE001
        pass
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from ontology import ledger as DL
        c = DL.db()
        row = c.execute("""select decision_id,decision_at,world_at,recorded_at,snapshot_id,prev_decision_id,
                                  stance,action,invalid_if,next_check,orders_json,price
                            from decision where skill=? and scope=? and world_at>=? and world_at<?
                              and coalesce(recorded_at,decision_at)<=?
                            order by world_at desc limit 1""",
                        (skill, code, f"{day}T00:00:00", f"{day}T{at}", f"{day}T{at}")).fetchone()
        c.close()
        if not row:
            return None
        cols = ["decision_id", "decision_at", "world_at", "recorded_at", "snapshot_id", "prev_decision_id",
                "stance", "action", "invalid_if", "next_check", "orders_json", "price"]
        d = dict(zip(cols, row))
        try:
            d["orders"] = json.loads(d.pop("orders_json") or "[]")
        except ValueError:
            d["orders"] = []
        return d
    except Exception:
        return None


def _since_prev(code, day, at, prev):
    """从 as-of 分钟线/信号算“上次决策到现在”的实际变化；只算已有分钟，不补未来。"""
    if not prev:
        return None
    try:
        prev_t = str(prev.get("world_at") or prev.get("decision_at") or "")[11:16]
        now_t = str(at)[:5]
        bars = []
        try:
            bars = (CS.minute_bars(day, at) or {}).get(code) or []
        except Exception:   # noqa: BLE001
            bars = []
        bars = [x for x in bars if prev_t < str(x.get("barTime") or "")[11:16] <= now_t]
        # 信号：上次决策之后到现在的本票信号
        sig = [x for x in WS.signal_rows(day, at, code) if prev_t < str(x.get("t") or "")[:5] <= now_t]
        if not bars:
            book = WS.latest_for_symbol(code, day, at)
            now_px = float((book or {}).get("p") or 0) or None
            prev_px = prev.get("price") or None
            return {"bars": 0, "from": prev_t, "to": now_t, "last": now_px, "prev_price": prev_px,
                    "signals": [{"t": x.get("t"), "sig": x.get("sig"), "px": x.get("px")} for x in sig],
                    "signals_count": len(sig), "source": "book_snap",
                    "pct_vs_prev_price": round((now_px / prev_px - 1) * 100, 2) if (prev_px and now_px) else None}
        first, last = bars[0], bars[-1]
        hi = max(float(x.get("high") or 0) for x in bars)
        lo = min(float(x.get("low") or 0) for x in bars)
        prev_px = prev.get("price") or float(first.get("open") or first.get("close") or 0) or None
        now_px = float(last.get("close") or 0) or None
        return {"bars": len(bars), "from": prev_t, "to": now_t, "high": hi, "low": lo, "last": now_px,
                "volume": sum(float(x.get("volume") or 0) for x in bars),
                "prev_price": prev_px, "now_price": now_px,
                "signals": [{"t": x.get("t"), "sig": x.get("sig"), "px": x.get("px")} for x in sig],
                "signals_count": len(sig), "source": "minute_live_or_book_snap",
                "pct_vs_prev_price": round((now_px / prev_px - 1) * 100, 2) if (prev_px and now_px) else None}
    except Exception:
        return None


def build_pack(store, skill, code, question, day, at, fact_builder=None, persona_builder=None, retrieval_builder=None):
    try:
        knowledge = get_context_pack(store, code, f"{day}T{at}", purpose="chain04", budget="small")
    except ContextPending:
        # as-of/新票缺情境：只用当时已完成的最近交易日补建，不伪造当日情境(11/2 09:33 百洋)
        from adapters import MarketAdapter
        prev = next((d.name for d in sorted((ROOT / "downloads" / "market").glob("20*"), reverse=True)
                     if d.name < day and (d / "kline_day.jsonl").exists()), None)
        if not prev:
            raise
        MarketAdapter(store).ingest_day(prev, "", [code])
        knowledge = get_context_pack(store, code, f"{day}T{at}", purpose="chain04", budget="small")
        knowledge.setdefault("missing", []).append(f"情境用最近完成日 {prev}，非当日盘中")
    names = CS.names(day)
    f01 = (fact_builder or fact01)(skill, code, day, at)
    stable, var, info = (persona_builder or CS.persona)(skill, [], [names.get(code) or code], [code])
    # 11/7 P3：live 也用 as-of 五维（不是 T-1 memory 的五维），和样本卡的 first_t 情境同口径。
    try:
        import dimensions as DM
        dims_now, feat_now = DM.build(day, code, at=at)
    except Exception as e:   # noqa: BLE001
        dims_now, feat_now = None, {"error": f"{type(e).__name__}: {e}"}
    pattern = ((dims_now or {}).get("pattern") if dims_now and dims_now.get("pattern") not in (None, "无数据")
               else knowledge["context"]["dimensions"]["pattern"])
    try:
        book_px = (WS.latest_for_symbol(code, day, at) or {}).get("p")
    except Exception:   # noqa: BLE001
        book_px = None
    builder = retrieval_builder or retrieve
    try:
        retrieval = builder(skill, code, names.get(code) or code, day, at, pattern, price=book_px)
    except TypeError:
        retrieval = builder(skill, code, names.get(code) or code, day, at, pattern)
    confidence_assessment = assess(n=0, coverage_ok=not retrieval["missing"])
    similar_samples = []
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "mentor" / "internal"))
        import similar as SM
        similar_samples = SM.similar(skill, code, dims_now or knowledge["context"]["dimensions"], day=day, n=5)
    except Exception:  # noqa: BLE001  无样本库=明确空，不伪造
        similar_samples = []
    # market-skill 统一语义层：只作情境提示/刹车，和 mentor persona 分开引用
    market_rules = []
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import market_knowledge as MK
        dims = dims_now or knowledge["context"]["dimensions"]
        mctx = {"theme": " ".join(dims.get("theme") or []), "theme_stage": dims.get("cycle_stage"),
                "emotion": dims.get("cycle_stage"), "board": dims.get("position") or dims.get("pattern"),
                "timing": "盘中", "pattern": dims.get("pattern"),
                "market": dims.get("cycle_stage") or "",
                "text": f"{code} {names.get(code) or code} {question} {dims.get('pattern') or ''}",
                "purpose": "card"}
        market_rules = [{k: r.get(k) for k in ("id", "family", "status", "title", "action", "why", "evidence", "polarity")}
                        for r in MK.match(mctx, top=3)]
    except Exception as e:  # noqa: BLE001
        market_rules = [{"error": f"{type(e).__name__}: {e}"[:160]}]
    world = WS.snapshot(day, at, code, knowledge=knowledge)
    state = market_current(store, code, day, at)
    windows = evaluate_windows(state)
    account = account_start(day, skill)
    topology = {}
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "mentor" / "internal"))
        import topology as TOPO
        topology = TOPO.compact(code, day)
    except Exception as e:   # noqa: BLE001  拓扑缺数据不拦咨询
        topology = {"err": repr(e)[:200], "as_of": day}
    mem = world.get("memory") or {}
    market_state = {k: v for k, v in state.items() if k != "pack"}
    market_state.update({
        "layer": "memory_then_now",
        "market_layer": "memory",
        "memory": {"as_of": mem.get("as_of"), "available_at": mem.get("available_at"),
                   "market": mem.get("market"), "dimensions": mem.get("dimensions"), "quality": mem.get("quality")},
        "now": world["now"], "now_as_of": world["as_of"], "snapshot_id": world["snapshot_id"],
        "now_dimensions": dims_now, "now_dimensions_as_of": world["as_of"],
        "world_missing": world.get("missing"), "world_stale": world.get("stale"),
        "provenance": world.get("provenance"),
    })
    now02 = live02(code, day, at)
    return {"contract_version": "1.1", "mode": "on_demand_mentor_consult", "skill": skill, "code": code,
            "name": names.get(code) or code, "question": question, "at": f"{day}T{at}",
            "snapshot_id": world["snapshot_id"],
            "world": {"snapshot_id": world["snapshot_id"], "as_of": world["as_of"], "missing": world.get("missing"),
                      "stale": world.get("stale")},
            "account_mode": "real_start_excluding_601988" if account else "no_account_no_order", "account": account,
            "account_scale": (account or {}).get("scaled"),
            "topology": topology,
            "facts01": f01, "linkage_4d": build_linkage(code, day), "persona_stable": stable, "persona_on_demand": var, "persona_info": info, "knowledge": knowledge,
            "market_state": market_state, "live02": now02, "decision_windows": windows,
            "prev_decision": (lambda p: {"decision": p, "since_prev": _since_prev(code, day, at, p)} if p else None)(_prev_decision(skill, code, day, at)),
            "similar_samples": similar_samples,
            "market_rules": market_rules,
            "strong_next_hint": {"liuyiqing": "strong_next §4.4：刘忆青卖点约=同状态次日冲高 P25~P30；赚在低吸时机，不在选股",
                                 "zhiyingjuexin": "strong_next §4.4：芷影卖点约=同状态次日冲高 P15~P20；本事在挑板，不在封板率"}.get(skill, "strong_next：强势股次日冲高回落，卖点别按中位数"),
            "retrieval": retrieval, "confidence_assessment": confidence_assessment}


def prompt_fast(pack):
    body = json.dumps(pack, ensure_ascii=False)
    return (f"[BOOT mentor-consult {pack['at']} {pack['skill']}]\n用户问：{pack['question']}\n"
            "时间语义：market_state.memory 是 T-1 及更早（记忆/纪律/打法，不是现在）；market_state.now / live02 是 T 日 as_of（每个值带 t/source/age_s/stale）。"
            "market_state.now.themes 是 ≤as_of 的涨停题材热度（exact=同标签群体；concepts=按+拆开、一只票可进多个，不等于独立家数），now.flow 是 ≤as_of 的行业/概念板块主力净流入（5 分钟一次）。"
            "now.midday 是午评/午间涨停分析（按 CLS 电报发布时间 as-of；02 只有摘要/标题，01 有全文）。"
            "now.market_context 是 A股指数 + 日经/KOSPI/恒生科技 + A50/小纳指 + 隔夜外围，每项带 t/source/age。"
            "两者冲突以 now 为准，并写出差异；不要把 memory 的涨停家数/板高当成现在。facts01 里的信号是索引，明细用 ./q signals 按类型/时段查。\n"
            "只按指定导师画像回答他/她在当前情境可能怎么做，给少量选择(最多3个)，不要替用户自动选择或成交。"
            "01事实、导师规则/案例、公共 verified 证据分层引用；相似案例必须写差异，不要求一模一样。"
            "优先读 similar_samples：写他当时怎么做/结果/与今天异同；persona 只作边界、风控和偏好，不背人格拍脑袋。"
            "market_rules 是 market-skill 的统一语义层（M/KD/KS/U），只作情境提示/刹车；引用写编号，不直接改方向。"
            "没有相似样本时明确说没有，不凭规则标题造动作。"
            "统计是概率底座：strong_next_hint 给卖点分位/市场基线；可做'虽然统计X但当前Y'的偏离，须写失效条件。"
            "必要查询已由代码执行并附 retrieval；retrieval 只放决策必需的聚合证据，逐条席位历史/窗口/分时/全量事件不硬塞。"
            "缺失项必须明说；需要更细数据只能用 ./q 的只读命名查询（like/window/wminute/events/signals/sql），不得凭感觉补。"
            "置信度不得超过 confidence_assessment.cap；只能降档。"
            "快版先给可执行观察方向，但必须有 stance/action/evidence/confidence/invalid_if/next_check；可带 choices/rules。\n"
            + SC.prompt_block("fast") + "\n"
            f"```json\n{body}\n```")


def prompt_slow(pack, fast):
    return ("复核上一轮快版，不重复全文：①主动找反例和最强反方 ②逐条核销 fast 引用的规则/案例是否同情境，写 shared/different "
            "③检查是否把候选/纯先验当成已核销 ④检查是否把系统BS当成导师真人BS ⑤给出修订和失效条件。"
            "仍只记录候选，不自动交易。输出完整修订 JSON，并增加 changes 数组。\n"
            + SC.prompt_block("slow06") + "\n"
            f"用户问题：{pack['question']}\n快版：\n```json\n{json.dumps(fast, ensure_ascii=False)}\n```")


def normalize_decision(obj):
    """只修类型，不补内容；缺 stance/action 等仍由schema拒绝。"""
    d = dict(obj or {})
    if isinstance(d.get("evidence"), dict):
        d["evidence"] = [f"{k}: {v}" for k, v in d["evidence"].items()]
    elif isinstance(d.get("evidence"), list):
        d["evidence"] = [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in d["evidence"]]
    elif isinstance(d.get("evidence"), str):
        d["evidence"] = [d["evidence"]]
    if isinstance(d.get("confidence"), str):
        d["confidence"] = {"raw": d["confidence"], "reason": "模型原文"}
    elif isinstance(d.get("confidence"), dict) and "raw" not in d["confidence"]:
        for key in ("value", "level", "cap"):
            if d["confidence"].get(key) is not None:
                d["confidence"]["raw"] = str(d["confidence"][key])
                break
    for key in ("stance", "action", "invalid_if", "next_check"):
        if not isinstance(d.get(key), str):
            d[key] = json.dumps(d.get(key), ensure_ascii=False)
    return d


class StageFormatError(RuntimeError):
    def __init__(self, stage, errors, missing=None, raw=""):
        self.stage, self.errors, self.missing, self.raw = stage, errors, missing or [], raw or ""
        super().__init__(f"{stage}格式失败: 缺字段={self.missing or '-'} 错误={errors}")


def normalized_result(result, stage="fast"):
    norm, errors, missing = SC.validate_stage(stage, getattr(result, "parsed", None))
    if errors:
        raise StageFormatError(stage, errors, missing, getattr(result, "result", ""))
    result.parsed = norm
    result.ok = True
    result.errors = []
    return result


def _finalize(result, stage):
    norm, errors, missing = SC.validate_stage(stage, getattr(result, "parsed", None))
    if not errors:
        result.parsed, result.ok, result.errors = norm, True, []
        return result
    raise StageFormatError(stage, errors, missing, getattr(result, "result", ""))


def ask_contract(session, prompt, sig, stage, timeout_s=None, effort=None, fork_from=None, parent_cost=0.0):
    """传输只要求 JSON 对象；这里做“归一化→阶段校验”；缺字段只定向修一次，不重放整包。"""
    try:
        if fork_from:
            r = session.ask(prompt, sig, timeout_s=timeout_s, effort=effort, fork_from=fork_from, parent_cost=parent_cost)
        else:
            r = session.ask(prompt, sig, timeout_s=timeout_s, effort=effort)
        return _finalize(r, stage)
    except StageFormatError as first:
        raw = (getattr(session.last_result, "result", "") or "").strip() or first.raw
        if raw:
            try:
                r = session.ask(SC.repair_prompt(stage, first.missing, raw, errors=first.errors), f"format-{sig}",
                                timeout_s=timeout_s, effort=effort)
                return _finalize(r, stage)
            except StageFormatError as second:
                raise StageFormatError(stage, second.errors, second.missing, raw) from second
            except RuntimeError:
                pass
        raise first
    except RuntimeError as first:
        raw = (getattr(session.last_result, "result", "") or "").strip()
        if raw:
            try:
                r = session.ask("只把上一答原样整理成完整 JSON 代码块，不新增分析、不调用工具。", f"format-{sig}",
                                timeout_s=timeout_s, effort=effort)
                return _finalize(r, stage)
            except (RuntimeError, StageFormatError):
                pass
        else:
            try:
                r = session.ask(prompt, f"retry-{sig}", timeout_s=timeout_s, effort=effort)
                return _finalize(r, stage)
            except (RuntimeError, StageFormatError):
                pass
        raise RuntimeError(f"{sig}失败: {first}") from first


def write_failure(out_dir, stage, err, ses=None):
    """失败也留档: 错误 + 模型原答；viewer 逐步显示，绝不把空对象补成决策。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    last = getattr(ses, "last_result", None) if ses is not None else None
    raw = getattr(last, "result", "") or ""
    doc = {"stage": stage, "ok": False, "error": str(err), "errors": getattr(last, "errors", []) or [],
           "at": dt.datetime.now().isoformat(timespec="seconds")}
    (out / f"{stage}.failed.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    if raw.strip():
        (out / f"{stage}.raw.md").write_text(raw, encoding="utf-8")
    return doc


def validate_orders(pack, decision):
    """06建议单：复用原G1~G7；无账户/缺数量/错误价格不得冒充可执行单。
    11/7 P0 修：每张单按自己的 code 取昨收/涨跌停/持仓；多票 pack 里没写 code 且价格不在本票范围的单直接拒绝，
    不能再把 600838/603955 的单拿 002708 的涨跌停去校验。"""
    import a_rules as AR
    import official_close as OC
    d = dict(decision or {})
    orders = d.get("orders") or []
    if not orders:
        d["order_gate"] = {"accepted": 0, "conditional": 0, "rejected": [], "warnings": []}
        return d
    accepted, conditional, rejected, warnings = [], [], [], []
    account = pack.get("account")
    day = pack["at"][:10]
    subject = pack["code"]
    subj_prev = OC.prev_close(subject, day) or None
    subj_up, subj_dn = AR.limit_prices(subject, day, prev_close=subj_prev) if subj_prev else (None, None)
    fresh_by_code = {}
    for o in orders:
        side = o.get("side")
        price, qty = o.get("price"), o.get("qty")
        # 条件单/市价单/动态价：合法观察指令，不是可执行限价单；不跑 G1~G7，也不丢
        if side not in ("BUY", "SELL") or not isinstance(price, (int, float)) or not isinstance(qty, int):
            conditional.append(o)
            continue
        if not account:
            rejected.append({"order": o, "errors": ["账户快照缺失"]})
            continue
        if qty <= 0 or price <= 0:
            rejected.append({"order": o, "errors": ["价格/数量必须为正"]})
            continue
        ocode = str(o.get("code") or "").strip()
        if not ocode:
            # 没写 code：只有当价格落在本票涨跌停范围内才允许默认本票；否则是别的票，缺 code 必须拒
            tick = AR.tick(subject)
            if subj_up and subj_dn and not (subj_dn - tick / 2 <= float(price) <= subj_up + tick / 2):
                rejected.append({"order": o, "errors": [f"缺 code: {price} 不在本票 {subject} 涨跌停 [{subj_dn:.2f},{subj_up:.2f}] 内，无法校验"]})
                continue
            ocode = subject
        pos = (account.get("positions") or {}).get(ocode) or {}
        cost = pos.get("cost")
        st = {"base": pos.get("qty") or 0, "avail": pos.get("sellable"), "cash": account.get("cash"), "orders": [],
              "fills": {"B": {"qty": 0, "avg": cost}, "S": {"qty": 0, "avg": 0}}, "hold_used": 0, "target": 0}
        prev = OC.prev_close(ocode, day) or cost or None
        book = current_book(ocode, day, pack["at"][11:19])
        fresh = bool(book and 0 <= clock_seconds(pack["at"][11:19]) - clock_seconds(book["t"]) <= 15)
        fresh_by_code[ocode] = {"book_t": (book or {}).get("t"), "fresh_3s_book": fresh}
        errors, warns = RG.check([("B" if side == "BUY" else "S", float(price), int(qty))], st, book if fresh else None, day, ocode, prev_close=prev)
        if not prev:
            warns.append(f"{ocode} G4 缺昨收，未校验涨跌停")
        if not fresh:
            warnings.append(f"{ocode} G5 无15秒内对手方盘口，未按最新盘口校验价格笼子")
        if ocode == subject:
            d["freshness"] = fresh_by_code[ocode]
        if errors:
            # 11/5: 复用 a_rules.lot_rule/round_qty 给出合法数量建议(股票100股/科创板200股/转债10张)
            r = AR.lot_rule(ocode)
            item = {"order": o, "code": ocode, "errors": errors, "unit": r["unit"]}
            if any(str(e).startswith("G2") for e in errors):
                qfix = AR.round_qty(ocode, int(qty))
                item["qty_fix"] = qfix
                up = (qfix + r["step"]) if qfix else r["min"]
                if up <= r["max_limit"]:
                    item["qty_up"] = up
            rejected.append(item)
        else:
            o["code"] = ocode   # 落盘时补全，后续订单/成交绑定不再猜
            accepted.append(o)
            warnings.extend(warns)
    d["freshness_by_code"] = fresh_by_code
    d["orders"] = accepted
    d["conditional_orders"] = conditional
    d["order_gate"] = {"accepted": len(accepted), "conditional": len(conditional),
                       "rejected": rejected, "warnings": list(dict.fromkeys(warnings))}
    return d


def record_consult(store, pack, payload, stage, cid, out_dir, cost_usd, raw=None):
    """按阶段落 case：03=辩论、04=候选、fast/06=决策；不再把 03/04 压成 stance/action。"""
    kind = SC.CONTRACTS.get(stage, SC.CONTRACTS["fast"])["kind"]
    payload = dict(payload or {})
    if raw:
        # 原答永远落盘(含失败前最后一次成功解析)，viewer 逐步审不被“只有结论”掩盖
        (Path(out_dir) / f"{stage}.raw.md").write_text(raw, encoding="utf-8")
    payload["confidence"] = clamp(payload.get("confidence"), pack.get("confidence_assessment") or assess(n=0))
    if kind == "decision":
        payload = validate_orders(pack, payload)
        hyp = payload.get("stance") or "未标"
        action = {"text": payload.get("action") or "未标", "skill": pack["skill"], "stage": stage,
                  "orders": payload.get("orders") or [], "conditional_orders": payload.get("conditional_orders") or [],
                  "order_gate": payload.get("order_gate"),
                  "system_bs": True, "mentor_real_bs": False, "auto_execute": False}
    elif kind == "debate":
        bull, bear = payload.get("bull") or [""], payload.get("bear") or [""]
        hyp = f"{payload.get('verdict') or '未标'}；多:{str(bull[0])[:80]}；空:{str(bear[0])[:80]}"
        action = {"text": "debate", "skill": pack["skill"], "stage": stage, "bull": payload.get("bull"),
                  "bear": payload.get("bear"), "skill_fit": payload.get("skill_fit"), "system_bs": True,
                  "mentor_real_bs": False, "auto_execute": False}
    else:
        main = payload.get("main") or {}
        hyp = f"主选 {main.get('code') or '未标'} {main.get('direction') or ''}".strip()
        action = {"text": "candidates", "skill": pack["skill"], "stage": stage, "main": main,
                  "candidates": payload.get("candidates") or [], "system_bs": True,
                  "mentor_real_bs": False, "auto_execute": False}
    now = dt.datetime.now().isoformat(timespec="seconds")
    case_id = f"consult:{cid}:{stage}"
    source_id = f"consult:{pack['at'][:10]}:{pack['skill']}"
    source = {"source_id": source_id, "type": "mentor_consult", "uri": str(Path(out_dir) / f"{stage}.json"),
              "source_time": now, "ingest_time": now, "parser_version": "consult-2", "quality_status": "ok"}
    validate_source_manifest(source)
    case = {"case_id": case_id, "subject": pack["code"], "context_id": pack["knowledge"]["context"]["context_id"],
            "issued_at": now, "available_at": now, "target_start": pack["at"][:10], "target_end": None,
            "hypothesis": hyp, "action": action, "outcome": {}, "label": "待核",
            "confidence": payload["confidence"], "epistemic": candidate(source="mentor_consult", as_of=now, evidence=[case_id]),
            "review_state": "candidate", "source_id": source_id}
    validate_case(case)
    store.upsert("source_manifest", source, "source_id")
    store.upsert("case_record", case, "case_id")
    store.link(case_id, "context", case["context_id"])
    store.link(f"facts01:{pack['at']}:{pack['code']}", "observed", case_id, {"builder": "chain_steps.build_01"})
    link_analogs(store, pack["knowledge"], case_id)
    out = Path(out_dir) / f"{stage}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = {"case": case, "cost_usd": cost_usd, "stage_kind": kind,
           "decision" if kind == "decision" else "debate" if kind == "debate" else "candidates": payload}
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    # 11/7 决策账本：只记最终 06 决策；两钟 + 证据输入；失败不影响咨询
    if kind == "decision":
        try:
            sys.path.insert(0, str(ROOT / "scripts"))
            from ontology import ledger as DL
            ctx = ((pack.get("knowledge") or {}).get("context") or {})
            inputs = []
            if ctx.get("context_id"):
                cf = DL.put_fact(fact_id=f"context:{ctx['context_id']}", kind="context", subject=pack["code"],
                                 predicate="context", object=ctx.get("context_id"),
                                 valid_from=ctx.get("as_of"), recorded_at=now, source_id=source_id,
                                 evidence=json.dumps(ctx, ensure_ascii=False)[:1000])
                inputs.append({"fact_id": cf["fact_id"], "role": "context"})
            for i, ev in enumerate((payload.get("evidence") or [])[:20]):
                h = hashlib.sha1(str(ev).encode("utf-8")).hexdigest()[:16]
                ef = DL.put_fact(fact_id=f"evidence:consult:{cid}:{h}", kind="evidence", subject=pack["code"],
                                 predicate="evidence", object=str(ev)[:500], recorded_at=now,
                                 source_id=source_id, evidence=str(ev)[:1000])
                inputs.append({"fact_id": ef["fact_id"], "role": "evidence", "weight": 1.0})
            alts = []
            for c in ((payload.get("candidates") or []) if isinstance(payload.get("candidates"), list) else []):
                if isinstance(c, dict) and c.get("code") and c.get("code") != pack["code"]:
                    alts.append({"skill": pack["skill"], "status": "considered",
                                 "reason": f"candidate {c.get('code')} {c.get('direction') or ''}"})
            world_at = pack.get("at") or now
            prev_id = ((pack.get("prev_decision") or {}).get("decision") or {}).get("decision_id")
            DL.log_decision(decision_id=f"consult:{cid}", trace_id=f"consult:{cid}",
                            scheduled_for=world_at, triggered_at=world_at,
                            decision_at=world_at, world_at=world_at, recorded_at=now,
                            snapshot_id=pack.get("snapshot_id"), prev_decision_id=prev_id,
                            skill=pack["skill"], regime=((ctx.get("dimensions") or {}).get("cycle_stage")),
                            scope=pack["code"], action=payload.get("stance") or payload.get("action"),
                            stance=payload.get("stance"), orders=payload.get("orders") or [],
                            invalid_if=payload.get("invalid_if"), next_check=payload.get("next_check"),
                            confidence_raw=((payload.get("confidence") or {}).get("raw") if isinstance(payload.get("confidence"), dict) else payload.get("confidence")),
                            confidence_cap=((payload.get("confidence") or {}).get("mechanical_cap") if isinstance(payload.get("confidence"), dict) else None),
                            price=((pack.get("live02") or {}).get("book") or {}).get("p"),
                            inputs=inputs, alternatives=alts)
            # 11/7 用户定 B: 只把真正推给用户的咨询单写成 trade_order（status=suggested），讨论单不写
            for i, o in enumerate(payload.get("orders") or [], 1):
                try:
                    code_o = str(o.get("code") or pack.get("code") or "")[-6:]
                    side_o = "买" if str(o.get("side") or "").upper() in ("BUY", "买") else "卖"
                    DL.log_order(f"consult:{cid}:o{i}", f"consult:{cid}", code_o, side_o,
                                 float(o.get("px") or 0), float(o.get("qty") or 0), "suggested", now, origin="live")
                except (TypeError, ValueError):
                    continue
        except Exception as e:   # noqa: BLE001
            print(f"[ledger] consult skip: {type(e).__name__}: {e}", file=sys.stderr)
        # 11/7 P1: 决策线程（append-only）——下一次决策/thread_watch 从这里读，不从 prompt 历史猜
        try:
            entry = THREADS.from_decision(pack, payload, cid, stage, recorded_at=now)
            THREADS.append(entry, day=pack["at"][:10], skill=pack["skill"], code=pack["code"])
        except Exception as e:   # noqa: BLE001
            print(f"[threads] consult skip: {type(e).__name__}: {e}", file=sys.stderr)
    # 11/2 用户令: 每一步都要有可读全文，viewer 不能只有 06 挂单
    (Path(out_dir) / f"{stage}.md").write_text("# " + stage + "\n\n```json\n" + json.dumps(payload, ensure_ascii=False, indent=1) + "\n```\n", encoding="utf-8")
    return case


def consult(store, skill, code, question, day, at, out_root, stage="fast", execute=False, session=None, pack_builder=None,
            timeout_s=None, effort=None):
    cid = consult_id(day, skill, code, question)
    out_dir = Path(out_root) / skill / cid
    if stage == "slow":
        try:
            pack = json.loads((out_dir / "pack.json").read_text(encoding="utf-8"))
            fast = json.loads((out_dir / "fast.json").read_text(encoding="utf-8"))["decision"]
            prompt = prompt_slow(pack, fast)
        except OSError:
            pack = (pack_builder or build_pack)(store, skill, code, question, day, at)
            prompt = prompt_fast(pack) + "\n本次是slow独立深审：直接完成反例、shared/different和失效条件复核，不另出快版。"
        retrieve_deferred(pack)
    else:
        try:
            pack = (pack_builder or build_pack)(store, skill, code, question, day, at)
        except ContextPending as e:
            return {"executed": False, "status": "pending_context", "consult_id": cid, "reason": str(e)}
        prompt = prompt_fast(pack)
    if not execute:
        return {"executed": False, "status": "dry", "consult_id": cid, "pack": pack, "prompt": prompt}
    # 11/3: fast/slow 会话按 consult_id 隔离；原来按 skill 共享会把上一只票的对话带进来
    ses = session or V2Session(day, out_dir / ("slow" if stage == "slow" else "fast"), system=(f"你只模拟用户点名的 {skill}，不混入其他导师人格。"
                                      "输出是候选系统BS，不是导师真人BS，不自动交易。公共知识只按材料里的认识论标记引用。"
                                      "必要数据必须先查；额外数据只允许 ./q 只读查询；置信度只能低于或等于机械上限。"),
                               tag=f"consult-{skill}", schema=SC.WIRE_SCHEMA,
                               allowed_tools=["Bash(./q:*)"], disallowed_tools=[x for x in NO_TOOLS if x != "Bash"])
    # 01/02 先落盘：即使 fast 超时，slow 仍可从同一份 pack 起步，viewer 也不会断在 02
    if stage == "fast":
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "pack.json").write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
        (out_dir / "01_facts.md").write_text(str(pack.get("facts01") or ""), encoding="utf-8")
        (out_dir / "02.md").write_text("```json\n" + json.dumps({"market_state": pack.get("market_state"), "live02": pack.get("live02"),
                                                                 "decision_windows": pack.get("decision_windows"),
                                                                 "knowledge_context": (pack.get("knowledge") or {}).get("context")},
                                                                ensure_ascii=False, indent=1) + "\n```\n", encoding="utf-8")
    cost0 = sum(x.get("usd") or 0 for x in ses.st.get("turns") or [])
    try:
        result = ask_contract(ses, prompt, f"{stage}-{code}", "slow06" if stage == "slow" else stage,
                              timeout_s=timeout_s, effort=effort)
    except (RuntimeError, StageFormatError) as e:
        write_failure(out_dir, stage, e, ses)
        raise
    cost_usd = sum(x.get("usd") or 0 for x in ses.st.get("turns") or []) - cost0
    case = record_consult(store, pack, result.parsed, stage, cid, out_dir, cost_usd, raw=getattr(result, "result", ""))
    # 11/5: 同样用 record_consult 落盘的 fast.json(已过 G1~G7)，不用 raw parsed
    validated = result.parsed
    try:
        doc = json.loads((out_dir / "fast.json").read_text(encoding="utf-8"))
        validated = doc.get("decision") or validated
    except (OSError, ValueError):
        pass
    return {"executed": True, "status": "ok", "consult_id": cid, "case_id": case["case_id"],
            "session_id": ses.st["sid"], "cost_usd": cost_usd, "decision": validated}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", required=True)
    ap.add_argument("--code", required=True)
    ap.add_argument("--question", required=True)
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--at", default=dt.datetime.now().strftime("%H:%M:%S"))
    ap.add_argument("--stage", choices=["auto", "fast", "slow"], default="auto")
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()
    if not (ROOT / "skills" / f"{skill_id(a.skill)}-skill" / "SKILL.md").exists():
        raise ValueError(f"未知 skill: {a.skill}")
    stage = a.stage if a.stage != "auto" else stage_for(a.at)
    out = ROOT / "results" / "_live" / a.date / "consult"
    store = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
    try:
        if a.execute and stage == "fast_slow":
            from full_chain import full_slow
            try:
                fast_result = consult(store, a.skill, a.code, a.question, a.date, a.at, out, "fast", True,
                                      timeout_s=CONFIG["fast"]["timeout_s"], effort=CONFIG["fast"]["effort"])
            except RuntimeError as e:
                fast_result = {"executed": False, "status": "failed", "error": str(e)}
            print(json.dumps({"stage": "fast", "result": fast_result}, ensure_ascii=False, indent=1), flush=True)
            slow_result = full_slow(store, a.skill, a.code, a.question, a.date, a.at, out,
                                    timeout_s=CONFIG["slow"]["timeout_s"], effort=CONFIG["slow"]["effort"])
            print(json.dumps({"stage": "slow", "result": slow_result}, ensure_ascii=False, indent=1), flush=True)
            return
        else:
            one_stage = "fast" if stage == "fast_slow" else stage
            cfg = CONFIG[one_stage]
            if a.execute and one_stage == "slow":
                from full_chain import full_slow
                r = full_slow(store, a.skill, a.code, a.question, a.date, a.at, out,
                              timeout_s=cfg["timeout_s"], effort=cfg["effort"])
            else:
                r = consult(store, a.skill, a.code, a.question, a.date, a.at, out, one_stage, a.execute,
                            timeout_s=cfg["timeout_s"], effort=cfg["effort"])
            r["planned_stage"] = stage
    finally:
        store.close()
    r.pop("pack", None)
    r.pop("prompt", None)
    print(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
