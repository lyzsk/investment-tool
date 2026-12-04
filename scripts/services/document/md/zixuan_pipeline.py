# -*- coding: utf-8 -*-
"""zixuan_pipeline.py — 自选管道（2026-11-09 晚 / 11-10 凌晨重构；零 token）

用户口径：沉淀做好了、采集数据有、人类分析有（md）、科学分析有（统计）——但代码串不起来。
本文件把链路串成一条线：
  ① 输入层：md 涨停分析 + 日线 + 题材库 + 龙虎榜 + 选手流水
  ② 沉淀层：K线族(shape_lib) + 市况(regime) + 买入腿T+1验证(leg_verify)
  ③ 分析层：题材生命周期(theme_lifecycle) + 个股强度 + 龙虎榜5日惯性 + K线族次日统计 + 选手加成
  ④ 决策层：自选池（全题材，普通5只/强势7只）+ LLM 结构化排序；focus 2~3 方向另存
  ⑤ 输出层：zixuan_card.md + zixuan_llm.json + 推送
用法：python zixuan_pipeline.py --date 2026-11-09 [--push]
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    str(ROOT / "scripts" / "services" / "market" / "internal"),
    str(ROOT / "scripts" / "services" / "kline" / "internal"),
    str(ROOT / "scripts" / "services" / "liveline" / "internal"),
    str(ROOT / "scripts" / "services" / "liveline" / "runtime"),
    str(ROOT / "scripts" / "services" / "lhb" / "internal"),
    str(ROOT / "scripts" / "utils" / "lib"),
]
import a_rules as AR
import md_analysis as MA
import theme_lifecycle as TL
import tzzb_flow as TF
import shape_lib as SL


def _load_day(D):
    out = {}
    f = ROOT / "downloads" / "market" / D / "kline_day.jsonl"
    if f.exists():
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            sym = str(o.get("symbol") or "")
            if sym.startswith(("sh000", "sz399")):   # 指数不进口径，避免 000026 飞亚达被 sh000026 覆盖
                continue
            out[sym[-6:]] = o
    return out


def _load_prev(D):
    base = ROOT / "downloads" / "market"
    days = sorted(p.name for p in base.iterdir() if p.is_dir() and p.name[:2] == "20" and p.name < D and (p / "kline_day.jsonl").exists())
    if not days:
        return {}
    out = {}
    for line in (base / days[-1] / "kline_day.jsonl").open(encoding="utf-8", errors="replace"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        sym = str(o.get("symbol") or "")
        if sym.startswith(("sh000", "sz399")):
            continue
        out[sym[-6:]] = o.get("close")
    return out


def _load_lhb(D):
    """龙虎榜：{code: {net, inst, seats}}"""
    out = {}
    f = ROOT / "downloads" / "lhb" / D.replace("-", ".") / "list.json"
    if not f.exists():
        return out
    try:
        j = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    for r in j.get("rows") or []:
        c = r.get("SECURITY_CODE")
        if c:
            out[c] = {"net": r.get("BILLBOARD_NET_AMT"), "inst": None, "reason": r.get("EXPLANATION")}
    return out


def _lhb_inertia(D, days=5):
    """龙虎榜资金惯性：近 5 个有完整 detail 的交易日，按票聚合
    net3/net5（净买额）、days（上榜天数）、streak（连续净买天数）、
    seat_repeat（同一买入席位跨日重复次数）、inst_net（机构净买）。
    数据底座：downloads/lhb/<date>/{list,detail}.json；缺 detail 的日子整日跳过，不猜。
    """
    try:
        import lhb_lib as LL
    except Exception:   # noqa: BLE001
        return {}
    dirs = sorted(p for p in (ROOT / "downloads" / "lhb").glob("2*")
                  if p.is_dir() and p.name.replace(".", "-") <= D)[-days:]
    daily = []
    for p in dirs:
        r = LL.load_day(p)
        if not r:
            continue
        date, stocks = r
        m = {}
        for st in stocks:
            code = st.get("code")
            prim = st.get("prim") or {}
            net = float(prim.get("BILLBOARD_NET_AMT") or 0)
            seats = st.get("seats") or []
            inst = sum(float(s.get("net") or 0) for s in seats if s.get("is_jg"))
            buys = [s.get("key") for s in seats if s.get("in_buy5") and float(s.get("net") or 0) > 0]
            m[code] = {"net": net, "inst": inst, "buy_seats": buys}
        daily.append((date, m))
    agg = {}
    for date, m in daily:
        for code, v in m.items():
            e = agg.setdefault(code, {"net_by_date": {}, "inst": 0.0, "seat_days": {}})
            e["net_by_date"][date] = e["net_by_date"].get(date, 0.0) + v["net"]
            e["inst"] += v["inst"]
            for k in v["buy_seats"]:
                e["seat_days"].setdefault(k, set()).add(date)
    out = {}
    for code, e in agg.items():
        dates = sorted(e["net_by_date"])
        nets = [e["net_by_date"][d] for d in dates]
        streak = 0
        for n in reversed(nets):
            if n > 0:
                streak += 1
            else:
                break
        out[code] = {"net3": sum(nets[-3:]), "net5": sum(nets), "days": len(nets),
                     "streak": streak, "inst_net": e["inst"],
                     "seat_repeat": sum(1 for ds in e["seat_days"].values() if len(ds) >= 2)}
    return out


def _p50(v):
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        try:
            return float(v[1])
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def _kline_bonus(r):
    """K线族次日统计 → 分数：族次日收/最高中位为正加分，样本 <100 不加。"""
    if not r:
        return 0.0
    n = int(r.get("n") or 0)
    if n < 100:
        return 0.0
    g = r.get("全期") or {}
    close_med = _p50(g.get("次日收 P25/中/P75"))
    high_med = _p50(g.get("次日最高 P25/中/P75"))
    return round(max(-3.0, min(4.0, 0.6 * close_med + 0.3 * high_med)), 2)


def _load_tzzb(D):
    """选手当日操作：扫 downloads/tzzb/*/state.json + change_bs 最新日期"""
    out = []
    base = ROOT / "downloads" / "tzzb"
    if not base.exists():
        return out
    for d in base.iterdir():
        if not d.is_dir() or d.name.startswith("_"):
            continue
        # state.json 有最新日期
        sf = d / "state.json"
        if not sf.exists():
            continue
        try:
            st = json.loads(sf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"ledger": d.name, "state": st.get("lastNavDate") or st.get("last")})
    return out


def _pct(day, prev, code):
    o = day.get(code)
    if not o:
        return 0.0
    p = prev.get(code)
    c = o.get("close") or 0
    return ((c / p - 1) * 100) if p else ((c / (o.get("preClose") or 1) - 1) * 100)


def _board_num(s):
    if not s or s == "--":
        return 0
    m = re.search(r"(\d+)板", s)
    return int(m.group(1)) if m else (1 if "首板" in s else 0)


def _strength(theme_info, stocks, day, prev, lhb, seed, inertia=None):
    """个股强度综合评分：板高 + 涨幅 + 成交额 + 当日龙虎榜 + 近5日资金惯性 + seed 加成。
    K线族次日统计在 build() 里二次加分（需要先查 shape_lib）。"""
    inertia = inertia or {}
    rows = []
    for s in stocks:
        code = s.get("code") or ""
        o = day.get(code) or {}
        pct = _pct(day, prev, code)
        amt = (o.get("amount") or 0) / 1e8
        l = lhb.get(code) or {}
        net = (l.get("net") or 0) / 1e8
        li = inertia.get(code) or {}
        net3 = float(li.get("net3") or 0) / 1e8
        net5 = float(li.get("net5") or 0) / 1e8
        days = int(li.get("days") or 0)
        streak = int(li.get("streak") or 0)
        repeat = int(li.get("seat_repeat") or 0)
        lhb_penalty = -min(2.0, 0.4 * max(0.0, -net3) + 0.2 * max(0.0, -net5))
        lhb_bonus = min(4.0, max(-2.0, 0.4 * max(0.0, net3) + 0.1 * max(0.0, net5)
                                 + 0.4 * days + 0.4 * streak + 0.5 * repeat + lhb_penalty))
        score = (_board_num(s.get("board")) * 3 + pct * 0.3 + min(amt, 30) * 0.1
                 + max(0, net) * 0.5 + _seed_bonus(code, seed) + lhb_bonus)
        rows.append({**s, "pct": pct, "amt": amt, "lhb_net": net,
                     "lhb_net3": net3, "lhb_net5": net5, "lhb_days": days,
                     "lhb_streak": streak, "lhb_seat_repeat": repeat,
                     "lhb_inst_net": float(li.get("inst_net") or 0) / 1e8,
                     "lhb_bonus": round(lhb_bonus, 2), "score": round(score, 2)})
    rows.sort(key=lambda x: -x["score"])
    return rows


def _load_seed(D):
    f = ROOT / "results" / "_live" / D / "watch_seed.json"
    if not f.exists():
        return {}
    try:
        j = json.loads(f.read_text(encoding="utf-8"))
        return {x["code"]: x for x in j.get("seed") or []}
    except (OSError, ValueError, KeyError):
        return {}


def _seed_bonus(code, seed):
    tags = (seed.get(code) or {}).get("tags") or []
    return (3 if "续板" in tags else 0) + (1 if "断板观察" in tags else 0) + (1.5 if any(x.startswith("字辈") for x in tags) else 0)


def _seed_stocks(D, filter_fn=None):
    """watch_seed 的续板/断板观察/字辈，转成统一候选结构；不按普通涨幅淘汰。"""
    seed = _load_seed(D)
    out = []
    for code, e in seed.items():
        if filter_fn and not filter_fn(code, e):
            continue
        tags = e.get("tags") or []
        role = "断板观察" if "断板观察" in tags else ("次龙头" if "续板" in tags else "跟风")
        out.append({"code": code, "name": e.get("name"), "role": role,
                    "board": "断板" if "断板观察" in tags else "续板",
                    "seal_t": None, "why": "；".join(e.get("why") or []), "seed_tags": tags})
    return out


def _virtual_zibei(D):
    """字辈动态生成：拼音组看 watch_seed.zibei；名称前缀组看活跃 seed。
    不写死东方/yang，未来西方字辈或其他共字炒作也走同一逻辑。
    """
    out = {}
    f = ROOT / "results" / "_live" / D / "watch_seed.json"
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    # ① watch_seed 已确认的跨行业拼音组，全部保留，不只 yang。
    for z in raw.get("zibei") or []:
        chars = z.get("chars") or []
        if not chars:
            continue
        tag = "字辈:" + "/".join(chars)
        rows = _seed_stocks(D, lambda c, e, tag=tag: tag in (e.get("tags") or []))
        if rows:
            py = z.get("py") or chars[0]
            out[f"{py}字辈"] = {"阶段": "发酵·玄学共振", "涨停家数": z.get("n", len(rows)),
                                "家数变化": z.get("sync3", 0), "最高板": 3,
                                "归因": f"watch_seed拼音组{py}：近10日{z.get('n')}只、3日同步{z.get('sync3')}只、跨{z.get('inds')}个行业。",
                                "个股": rows}
    # ② 名称前缀组：只依赖活跃 seed 的共字，不预设东方。≥2只且有续板/断板记录才成组。
    groups = {}
    for e in _load_seed(D).values():
        name = str(e.get("name") or "")
        if len(name) < 2:
            continue
        groups.setdefault(name[:2], []).append(e)
    for first, entries in groups.items():
        if len(entries) < 2:
            continue
        rows = _seed_stocks(D, lambda c, e, entries=entries: c in {x["code"] for x in entries})
        if not rows:
            continue
        theme = f"{first}字辈"
        if theme in out:
            continue
        out[theme] = {"阶段": "发酵·字辈共振", "涨停家数": len(entries), "家数变化": len(entries),
                      "最高板": 3, "归因": f"活跃seed中{len(entries)}只名称以「{first}」开头，含续板/断板连续演进。",
                      "个股": rows}
    return out


def _seed_for_theme(D, theme):
    """把 watch_seed 中属于该题材的续板/断板观察并入，不只看当日 md 涨停榜。"""
    try:
        import world_snapshot as WS
        u = WS.themes_union(D, "15:00:00") or {}
    except Exception:   # noqa: BLE001
        u = {}
    def match(code, _e):
        ts = ((u.get("code") or {}).get(code, {}).get("themes") or [])
        return any(theme == x or theme in x or x in theme for x in ts)
    return _seed_stocks(D, match)


CATALYST_NOTES = {
    "2026-11-10": {
        "AI 应用": ("Anthropic 于 11/9~11/10 发布 Claude Fable 5.2 / Mythos 5.2：速度最高 +30%、API 降价约 20%、"
                    "可协调 1000+ 个子 agent；美股 AI 软件先驱指数 +2.8%、AI 赢家指数 +5.7%、IGV +2.61%，"
                    "TTD +10%、NET +7%、TEM/U +5%、PLTR/APP +3%。A 股 11/10 AI 应用 5 家首板："
                    "新炬网络、佳创视讯、天地在线、永吉股份、丝路视觉；机械生命周期标“一日游”，但催化级别高，按发酵候选处理。"),
    },
}


US_MARKET_NOTES = {
    "2026-11-10": ("11/9 美股收盘：道指 +2.15%、纳指 +2.74%、标普 +2.34%、费半 +6.85%；"
                   "AI 软件先驱指数 +2.8%、AI 赢家指数 +5.7%、IGV +2.61%，TTD +10%、NET +7%、TEM/U +5%。"
                   "11/10 22:30 开盘：道指 -0.48%、标普 -0.66%、纳指 -0.83%，英伟达 -2.77%、微软 -0.59%、谷歌 +0.11%；"
                   "00:00 纳指期货 -0.98%。细分：AI 应用/软件相对强；半导体内部强弱分化"
                   "（英伟达 -2.77%，台积电 +2.03%、博通 +3.60%），算力整体承压。"),
}


def _md_text(D):
    ps = sorted((ROOT / "md").glob(f"*/{D}.md"))
    return ps[-1].read_text(encoding="utf-8", errors="replace") if ps else ""


def _md_section(text, header):
    i = text.find(header)
    if i < 0:
        return ""
    j = len(text)
    for mark in ("\n#### ", "\n### ", "\n## "):
        k = text.find(mark, i + len(header))
        if k > i:
            j = min(j, k)
    return text[i + len(header):j].strip()


def _prev_tdays(D, n):
    days = sorted(p.stem for p in (ROOT / "md").glob("*/20??-??-??.md") if p.stem < D)
    return days[-n:]


def _load_up_reviews(D, days=5):
    """B站 UP（桃哥/趋势天哥/卢本圆）最近 md 复盘；没有就明确 missing，不硬编。"""
    out, missing = [], []
    labels = {"桃哥": "#### 股市 - 桃哥复盘", "趋势天哥": "#### 趋势天哥", "卢本圆": "#### 卢本圆复盘"}
    ds = [D] + _prev_tdays(D, days)
    for name, header in labels.items():
        hit = None
        for d in ds:
            t = _md_section(_md_text(d), header)
            if len(t) >= 30:
                hit = {"up": name, "date": d, "text": t[:800]}
                break
        if hit:
            out.append(hit)
        else:
            missing.append(f"{name}: 最近{len(ds)}个交易日 md 无复盘内容（待 B站 sum/蒸馏）")
    return {"items": out, "missing": missing}


def _load_up_skills():
    """UP skill 的沉淀：rules_index 摘要 + 最近 case_log/samples；主观层。"""
    out = []
    for sk in ("taoge", "qushitiange", "lubenyuan"):
        base = ROOT / "skills" / f"{sk}-skill" / "persona"
        rules = []
        idx = base / "rules_index.md"
        if idx.exists():
            rules = [l.strip()[:220] for l in idx.read_text(encoding="utf-8", errors="replace").splitlines()
                     if l.strip().startswith("- ")][:8]
        recent = []
        for p in (base / "case_log" / "index.md", base / "samples.jsonl"):
            if p.exists():
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
                recent += [l.strip()[:220] for l in lines[-3:]]
        out.append({"skill": sk, "rules_index": rules, "recent": recent})
    return out


def _load_market_evolution(D, n=5):
    """T-n→T 的盘面演进：每日涨停概况 + top3 题材（用 theme_lifecycle.analyze）。"""
    out = []
    days = _prev_tdays(D, n - 1) + [D]
    for d in days:
        try:
            life = TL.analyze(d)
            top = sorted(life.items(), key=lambda kv: -int(kv[1].get("涨停家数") or 0))[:3]
            themes = [{"theme": t, "n": int(v.get("涨停家数") or 0), "stage": v.get("阶段"),
                       "max_board": v.get("最高板")} for t, v in top]
        except Exception:   # noqa: BLE001
            themes = []
        m = re.findall(r"\*\*概况：\*\*\s*(.*)", _md_text(d))
        out.append({"date": d, "market": (m[-1].strip() if m else ""), "top_themes": themes})
    return out


def _load_user_review(D):
    """用户复盘：只作为“规则候选/待观察”输入；prompt 明确忽略持仓金额/已结算/情绪。"""
    for p in (Path.home() / "Downloads" / f"review_{D}.txt", ROOT / "downloads" / "review" / f"{D}.md"):
        if p.exists():
            return {"source": str(p), "text": p.read_text(encoding="utf-8", errors="replace")[:4000]}
    return {"source": None, "text": "", "missing": "未找到当日复盘文件"}


def _load_taoge_concepts(D):
    """用户贴的桃哥概念图 → 结构化补充（top/bottom/机器人细分）；没有就跳过。"""
    for p in (ROOT / "results" / "_live" / D / "taoge_concepts.json",
              ROOT / "downloads" / "wx_images" / D / "concept_map.json"):
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                pass
    return None


def _load_tzzb_personas(players):
    """tzzb 沉淀：top 选手的 profile_index / rules_index 摘要；和 player_pool 当日流水一起看。"""
    out = []
    try:
        _ledgers = json.loads((ROOT / "scripts" / "services" / "mentor" / "tzzb" / "tzzb_ledgers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _ledgers = []
    _skill_of = {str(x.get("ledger")): (x.get("skill") or x.get("ledger")) for x in _ledgers}
    for p in (players or [])[:6]:
        lid = str(p.get("ledger") or "")
        if not lid:
            continue
        sid = p.get("skill") or _skill_of.get(lid) or lid
        base = ROOT / "skills" / f"{sid}-skill" / "persona"
        prof = base / "profile.md"
        idx = base / "profile_index.md"
        rules = base / "rules_index.md"
        out.append({
            "ledger": lid, "name": p.get("name"), "ret20": p.get("ret20"), "ret5": p.get("ret5"),
            "profile": (prof.read_text(encoding="utf-8", errors="replace")[:700] if prof.exists() else ""),
            "profile_index": [l.strip()[:220] for l in idx.read_text(encoding="utf-8", errors="replace").splitlines()
                              if l.strip().startswith("- ")][:6] if idx.exists() else [],
            "rules_index": [l.strip()[:220] for l in rules.read_text(encoding="utf-8", errors="replace").splitlines()
                            if l.strip().startswith("- ")][:6] if rules.exists() else [],
        })
    return out


def _market_context(D, players=None):
    """外部情境：当日 md 电报(辅助) + 期货 + 美股(可选) + UP复盘/技能 + tzzb 沉淀 + T-n→T 演进 + 用户复盘 + 桃哥概念图。
    不联网；只读本地已落盘内容。LLM 必须把这些和题材/资金/K线一起看。"""
    ctx = {"asof": D, "telegraph": [], "futures": [], "us_market": US_MARKET_NOTES.get(D, ""),
           "catalysts": CATALYST_NOTES.get(D, {}),
           "up_reviews": _load_up_reviews(D), "up_skills": _load_up_skills(),
           "tzzb_personas": _load_tzzb_personas(players),
           "market_evolution": _load_market_evolution(D), "user_review": _load_user_review(D),
           "taoge_concepts": _load_taoge_concepts(D)}
    mds = sorted((ROOT / "md").glob(f"*/{D}.md"))
    if mds:
        lines = mds[-1].read_text(encoding="utf-8", errors="replace").splitlines()
        try:
            i = next(i for i, l in enumerate(lines) if l.strip() == "## 加红电报")
            keys = ("AI", "应用", "Fable", "Anthropic", "美股", "纳指", "纳斯达克", "软件", "Agent",
                    "IPO", "英伟达", "半导体", "OpenAI", "算力")
            for l in lines[i + 1:]:
                if l.startswith("## "):
                    break
                if l.startswith("- [") and any(k.lower() in l.lower() for k in keys):
                    ctx["telegraph"].append(l.strip()[:600])
            ctx["telegraph"] = ctx["telegraph"][-6:]
        except StopIteration:
            pass
    fp = ROOT / "downloads" / "futures" / f"{D}.md"
    if fp.exists():
        ctx["futures"] = [l.strip() for l in fp.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()][:12]
    return ctx


def _next_day(D):
    """11/13 用户令：下一交易日按 A 股日历（复用 a_rules.is_trade_day：日线交易日序列 + holiday/2026.json 假日表），不能只跳周末。"""
    d = dt.date.fromisoformat(D) + dt.timedelta(days=1)
    while not AR.is_trade_day(d):
        d += dt.timedelta(days=1)
    return d.isoformat()


def _user_watchlist(D, plan):
    """用户最新《自选→全部》快照（watchlist_<date>.json，回退 watchlist_user.json 最新 MM/DD自选 组），
    附当日行情/题材/角色；作为 LLM 卡的基准池（2026-11-12 用户令）。"""
    wl = []
    fs = sorted((ROOT / "scripts" / "services" / "liveline" / "internal").glob("watchlist_20*.json"))
    if fs:
        try:
            wl = (json.loads(fs[-1].read_text(encoding="utf-8")) or {}).get("items") or []
        except (OSError, ValueError):
            wl = []
    if not wl:
        try:
            uw = json.loads((ROOT / "scripts" / "services" / "liveline" / "internal" / "watchlist_user.json").read_text(encoding="utf-8"))
            groups = uw.get("groups") or {}
            ks = sorted(k for k in groups if re.fullmatch(r"\d{2}/\d{2}自选", str(k)))
            wl = groups.get(ks[-1]) if ks else []
        except (OSError, ValueError):
            wl = []
    kl = _load_day(D)
    meta = {str(s.get("code")): (t.get("theme"), s.get("role"))
            for t in plan.get("themes") or [] for s in t.get("stocks") or []}
    out = []
    for item in wl:
        if isinstance(item, (list, tuple)):
            code, name = item[0], (item[1] if len(item) > 1 else "")
        else:
            code, name = item.get("code"), item.get("name") or ""
        code = str(code or "")[-6:]
        if not code:
            continue
        o = kl.get(code) or {}
        pc = o.get("preClose") or 0
        pct = round((o["close"] / pc - 1) * 100, 2) if o.get("close") and pc else None
        th, role = meta.get(code, ("", ""))
        out.append({"code": code, "name": name, "close": o.get("close"), "pct": pct,
                    "theme": th, "role": role})
    return out


def _load_recent(D, n=5):
    """最近 n 个交易日（含 D）的日线：{code: [rows 按日期升序]}；指数不进。"""
    base = ROOT / "downloads" / "market"
    days = sorted(p.name for p in base.iterdir()
                  if p.is_dir() and p.name[:2] == "20" and p.name <= D and (p / "kline_day.jsonl").exists())
    out = {}
    for d in days[-n:]:
        for line in (base / d / "kline_day.jsonl").open(encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            sym = str(o.get("symbol") or "")
            if sym.startswith(("sh000", "sz399")):
                continue
            out.setdefault(sym[-6:], []).append(o)
    return out


def _limit_pct(code, name):
    nm = str(name or "").upper()
    if "ST" in nm:
        return 5.0
    if code.startswith(("300", "301", "688", "689")):
        return 20.0
    if code.startswith(("8", "4", "9")):
        return 30.0
    return 10.0


def _zt_state(bars, code, name):
    if not bars:
        return {}
    pct = _limit_pct(code, name)
    def lim(o):
        lu = o.get("limitUp")
        if lu:
            return float(lu)
        pc = o.get("preClose") or 0
        return round(pc * (1 + pct / 100), 2) if pc else 0
    def zt(o):
        l = lim(o)
        return bool(l) and (o.get("close") or 0) >= l - 0.005
    def zb(o):
        l = lim(o)
        return bool(l) and (o.get("high") or 0) >= l - 0.005 and (o.get("close") or 0) < l - 0.005
    today, prev = bars[-1], (bars[-2] if len(bars) > 1 else None)
    board = 0
    for o in reversed(bars):
        if zt(o):
            board += 1
        else:
            break
    prev_board = 0
    if len(bars) > 1:
        for o in reversed(bars[:-1]):
            if zt(o):
                prev_board += 1
            else:
                break
    return {"board": board, "prev_board": prev_board,
            "today_zt": zt(today), "prev_zt": bool(prev and zt(prev)),
            "today_zb": zb(today),
            "pct": round(((today.get("close") or 0) / (today.get("preClose") or 1) - 1) * 100, 2)}


def _user_theme_map():
    """用户自选分组 → 每只票的题材（具体组优先；观察/今日操作 只作兜底）。"""
    try:
        d = json.loads((ROOT / "scripts" / "services" / "liveline" / "internal" / "watchlist_user.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    groups = d.get("groups") or {}
    out = {}
    order = ("光伏", "传媒", "冰雪", "固态", "机器人", "AI/算力", "绿电", "特高压", "宏观",
             "观察", "今日操作")
    for g in order:
        for item in groups.get(g) or []:
            code = str((item[0] if isinstance(item, (list, tuple)) else item.get("code")) or "")[-6:]
            if code and code not in out:
                out[code] = g
    return out


def _today_review_summary(D):
    fs = sorted((ROOT / "scripts" / "dfcf" / "snapshots").glob(f"review_{D}*.md"))
    if not fs:
        return ""
    try:
        return fs[-1].read_text(encoding="utf-8", errors="replace")[:6000]
    except OSError:
        return ""


def _market_rules(plan):
    """market-skill 统一语义层：按题材阶段/板高/市况取相关 M/KD/KS/U（只作情境刹车）。"""
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "market" / "internal"))
        import market_knowledge as MK
        mkt = plan.get("market") or {}
        limit_n = mkt.get("limit_up_count")
        market = f"涨停{limit_n}家" if limit_n is not None else ""
        out, seen = [], set()
        for t in plan.get("themes") or []:
            board = ""
            for s in t.get("stocks") or []:
                m = re.search(r"(\d+)\s*板", str(s.get("board") or ""))
                if m:
                    board = f"{int(m.group(1))}板"
                    break
            ctx = {"theme": t.get("theme"), "theme_stage": t.get("stage"), "emotion": t.get("stage"),
                   "board": board, "timing": "T+1选股", "market": market, "pattern": "",
                   "text": f"{t.get('theme')} {t.get('stage')} " + " ".join(str(s.get("name") or "") for s in (t.get("stocks") or [])[:3]),
                   "purpose": "card"}
            for r in MK.match(ctx, top=2):
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                out.append({"id": r["id"], "family": r["family"], "status": r["status"],
                            "title": r["title"][:120], "action": (r.get("action") or r.get("rule") or "")[:240],
                            "why": r.get("why") or [], "evidence": r.get("evidence") or {},
                            "polarity": r.get("polarity")})
                if len(out) >= 8:
                    return out
        return out
    except Exception:  # noqa: BLE001
        return []


def _t1_plan(D, plan):
    """T-1 预判：明日参照物 / 连板 / 断板 / 炸板 / 板块弱→切换 / 演进。
    数据：用户 86 自选 + plan 题材/角色/龙虎榜/K线族 + 最近 5 日线 + 用户自选分组 + 沉淀池。"""
    uw = plan.get("user_watchlist") or []
    recent = _load_recent(D, 5)
    plan_map = {}
    for t in plan.get("themes") or []:
        for s in t.get("stocks") or []:
            plan_map[str(s.get("code"))] = (t, s)
    user_theme = _user_theme_map()
    stages = {str(t.get("theme")): str(t.get("stage") or "") for t in plan.get("themes") or []}
    weak_themes = {k for k, v in stages.items() if ("退潮" in v or "分歧" in v)}
    strong_themes = {k for k, v in stages.items() if ("发酵" in v or "新生" in v or "共振" in v)}
    rows = []
    for item in uw:
        code = str(item.get("code") or "")[-6:]
        name = item.get("name") or ""
        if not code:
            continue
        if code[:2] in ("11", "12"):
            rows.append({"code": code, "name": name, "theme": "转债", "role": "转债",
                         "state": "转债", "board": 0, "pct": item.get("pct"), "why": "T+0"})
            continue
        st = _zt_state(recent.get(code) or [], code, name)
        if not st:
            continue
        t, ps = plan_map.get(code, (None, {}))
        theme = (t or {}).get("theme") or user_theme.get(code) or "其他自选"
        role = (ps or {}).get("role") or ("龙头" if st.get("board", 0) >= 3 else "")
        if st["today_zt"] and st["board"] >= 2:
            state = "连板接力"
        elif st["prev_zt"] and not st["today_zt"]:
            state = "断板观察"
        elif st["today_zb"]:
            state = "炸板观察"
        elif theme in weak_themes and not st["today_zt"]:
            state = "板块弱观察"
        else:
            state = "其他"
        r = (ps or {}).get("kline_obj") or (SL.query(code, D) if code not in plan_map else None)
        g = (r or {}).get("全期") or {}
        rows.append({
            "code": code, "name": name, "theme": theme, "role": role, "state": state,
            "board": st.get("board", 0), "prev_board": st.get("prev_board", 0), "pct": st.get("pct"),
            "today_zt": st.get("today_zt"), "prev_zt": st.get("prev_zt"), "today_zb": st.get("today_zb"),
            "stage": stages.get(theme, ""), "why": (ps or {}).get("why") or theme,
            "kline_family": (r or {}).get("fam"), "kline_asof": (r or {}).get("asof"),
            "kline_stats": ({k: g.get(k) for k in ("n", "次日收 P25/中/P75", "次日最高 P25/中/P75")} if r else None),
        })
    # 参照物：龙头/最高板/断板核心/字辈核心（优先自选内，也可含 plan 内的市场风向标）
    refs = []
    for s in rows:
        if s["state"] in ("转债", "其他"):
            continue
        if s["role"] in ("龙头", "情绪") or s["board"] >= 3 or (s["prev_zt"] and s["board"] >= 2):
            refs.append(s)
    refs = sorted(refs, key=lambda x: (-x["board"], x["name"]))[:10]
    states = {}
    for s in rows:
        states.setdefault(s["state"], []).append(s)
    switches = []
    for wt in sorted(weak_themes):
        cands = [s for s in rows if s["theme"] in strong_themes
                 and (s["state"] in ("连板接力", "炸板观察") or (s["state"] == "断板观察" and (s.get("pct") or 0) > 0))]
        cands = sorted(cands, key=lambda x: (-x["board"], x["name"]))[:4]
        if cands:
            switches.append({"weak": wt, "strong": sorted(strong_themes)[:5],
                             "candidates": [{"code": s["code"], "name": s["name"], "theme": s["theme"],
                                             "state": s["state"], "board": s["board"]} for s in cands]})
    evolution = [
        {"state": "连板接力", "tomorrow": "看竞价/封单；竞价强或一字=持，开板看回封", "day_after": "断板即看承接，不反包则退", "invalid_if": "竞价低开>3%且不收回"},
        {"state": "断板观察", "tomorrow": "看竞价/承接；反包或回封=修复，低开低走=退潮", "day_after": "连续走弱则从池中移出", "invalid_if": "次日再跌停/跌破前低"},
        {"state": "炸板观察", "tomorrow": "看是否反包；低开缩量=弱，放量反包=修复", "day_after": "两日不反包=退", "invalid_if": "高开低走且放量"},
        {"state": "板块弱观察", "tomorrow": "看弱板块是否继续弱；强板块家数/高度是否上升", "day_after": "切换成立则跟强板块，不成立则等", "invalid_if": "弱板块反包且强板块退"},
        {"state": "参照物", "tomorrow": "只看看强弱，不买；它断板=周期转弱信号", "day_after": "观察其补跌/反包决定情绪方向", "invalid_if": "参照物自身缩量走弱"},
    ]
    counts = {k: len(v) for k, v in states.items()}
    counts["universe"] = len({s["code"] for s in rows})
    counts["watchlist"] = len(uw)
    counts["plan_stocks"] = sum(len(t.get("stocks") or []) for t in plan.get("themes") or [])
    counts["themes"] = len(stages)
    counts["kline_covered"] = sum(1 for s in rows if s.get("kline_family") is not None)
    counts["weak_themes"] = len(weak_themes)
    counts["strong_themes"] = len(strong_themes)
    return {
        "asof": D,
        "market": plan.get("market") or {},
        "themes": [{"theme": k, "stage": v} for k, v in stages.items()],
        "reference": [{"code": s["code"], "name": s["name"], "theme": s["theme"], "role": s["role"],
                       "board": s["board"], "state": s["state"], "why": s["why"]} for s in refs],
        "states": {k: [{"code": s["code"], "name": s["name"], "theme": s["theme"], "role": s["role"],
                        "board": s["board"], "prev_board": s.get("prev_board", 0),
                        "pct": s.get("pct"), "stage": s.get("stage", ""),
                        "kline_stats": s.get("kline_stats")} for s in v] for k, v in states.items()},
        "switches": switches,
        "evolution": evolution,
        "counts": counts,
        "reused": ["theme_lifecycle(plan stages)", "shape_lib(SL.query)", "LHB plan fields",
                   "player_pool/context", "watchlist_user groups", "zixuan_pool history",
                   "review_2026-11-12_preliminary.md", "5-day kline"],
    }


def _t1_section(t1):
    if not t1:
        return ""
    out = ["## T-1 预判（明日参照物/断板/连板/切换）"]
    refs = t1.get("reference") or []
    if refs:
        out.append("【明日参照物·只看强弱】")
        out += [f"- {r['name']}({r['code']}) {r['theme']}·{r['role'] or '—'}·{r['board']}板·{r['state']}" for r in refs[:8]]
    for key, title in (("连板接力", "【连板接力】"), ("断板观察", "【断板观察】"),
                       ("炸板观察", "【炸板观察】"), ("板块弱观察", "【板块弱观察】")):
        arr = (t1.get("states") or {}).get(key) or []
        if not arr:
            continue
        out.append(title)
        def _b(s):
            return f"昨{s.get('prev_board', 0)}板" if key == "断板观察" else f"{s['board']}板"
        out += [f"- {s['name']}({s['code']}) {s['theme']}·{_b(s)}·{(s.get('pct') or 0):+.2f}%"
                + (f"｜同族次日收{s['kline_stats']['次日收 P25/中/P75']}" if s.get("kline_stats") else "")
                for s in arr[:8]]
    sw = t1.get("switches") or []
    if sw:
        out.append("【板块弱→切换】")
        for x in sw[:3]:
            names = "、".join(f"{c['name']}({c['state']})" for c in x.get("candidates") or [])
            out.append(f"- {x['weak']} 弱 → 看 {x.get('strong') or []}；候选：{names}")
    out.append("【演进】")
    out += [f"- {e['state']}：明天 {e['tomorrow']}；后天 {e['day_after']}；失效：{e['invalid_if']}" for e in (t1.get("evolution") or [])]
    c = t1.get("counts") or {}
    out.append(f"- 覆盖：自选 {c.get('watchlist')} 只 / 全池 {c.get('universe')} / 题材 {c.get('themes')} / K线族 {c.get('kline_covered')} / 状态 {c}")
    return "\n".join(out)


def build(D):
    day, prev = _load_day(D), _load_prev(D)
    life = TL.analyze(D)
    life.update(_virtual_zibei(D))
    lhb = _load_lhb(D)
    tzzb = _load_tzzb(D)
    flow = TF.today(D)
    seed = _load_seed(D)
    inertia = _lhb_inertia(D)
    try:   # 11/11 用户批：只让全期/近20日/近5日 top 的 3~6 位选手进入 tie-breaker
        players = TF.top_players(D)
    except Exception as e:   # noqa: BLE001
        players = []
        print(f"[zixuan] top_players 失败: {e!r}", file=sys.stderr)
    try:
        top_flow = TF.flow_for(D, players, flow)
    except Exception as e:   # noqa: BLE001
        top_flow = {}
        print(f"[zixuan] flow_for 失败: {e!r}", file=sys.stderr)
    wl = json.loads((ROOT / "scripts" / "services" / "liveline" / "internal" / "watchlist_user.json").read_text(encoding="utf-8"))
    watch = {c for c, n in (wl.get("groups") or {}).get("11/11自选", [])}
    focus = [t for t, v in TL.focused(D, top=6) if t not in ("其他", "ST 股")]
    # 11/11 用户批：机械生命周期会把“全是首板”的 AI 应用标成一日游；有催化且家数≥5 的题材也要进自选池
    focus += [t for t, v in life.items()
              if int(v.get("涨停家数") or 0) >= 5 and t not in focus and t not in ("其他", "ST 股")]
    focus += [t for t in life if t.endswith("字辈")]
    focus = list(dict.fromkeys(focus))   # 去重：top6/家数≥5/字辈可能重复同一组
    L = [f"📋 **{D} 收盘 → T+1 自选清单**", "", "按题材排序；★=已在《全部》自选；只列聚焦方向，不拿观察池凑数。", ""]
    try:
        import regime_intraday as RI
        import regime_day as RD
        ri = RI.get(D) or {}
        rg = RD.get(D) or {}
        if ri.get("market_tag"):
            L.append(f"大盘：{ri['market_tag']}" + (f"（分水岭 {ri.get('分水岭')}）" if ri.get("分水岭") else "") + f" · {rg.get('标签', '市况未知')}")
            tp = RD.transitions().get(rg.get("分级")) if rg.get("分级") else None
            if tp:
                L.append("明日概率：" + " / ".join(f"{k} {v:.0%}" for k, v in tp.items() if k != "n"))
            L.append("")
    except Exception:   # noqa: BLE001
        pass
    ctx = _market_context(D, players)
    plan = {"date": D, "target_date": _next_day(D), "source": "zixuan_pipeline",
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"), "data_asof": D,
            "themes": [], "player_pool": players, "context": ctx,
            "flow_rule": "全期/近20日/近5日三窗口 top；交集不足 3 位时放宽到 2/3 窗口，取 3~6 位；只做同级 tie-breaker，LLM 生成时由 LLM 最终选择",
            "market": {"limit_up_count": sum(1 for c, o in day.items()
                                            if not c.startswith(("11", "12")) and o.get("limitUp")
                                            and (o.get("close") or 0) >= o["limitUp"] - 0.005)}}
    try:
        vfs = sorted(p for p in (ROOT / "results" / "_live").glob("20*/leg_verify.json") if p.parent.name <= D)
        if vfs:
            vv = json.loads(vfs[-1].read_text(encoding="utf-8"))
            plan["verification"] = {"verified_date": vv.get("verified_date"), "matched": vv.get("matched"),
                                    "stats": vv.get("全部") or {}}
    except Exception:   # noqa: BLE001
        pass
    L.append("## 路由")
    L.append(f"- 输入：md {len(MA.parse(D))} 题材 · 日线 {len(day)} 只 · 龙虎榜 {len(lhb)} 只 · 选手 {len(tzzb)} 账本")
    L.append("")
    # 聚焦方向
    for ti, t in enumerate(focus, 1):
        v = life.get(t) or {}
        stocks = v.get("个股") or []
        if len(stocks) < 2:
            continue
        ranked = _strength(v, stocks, day, prev, lhb, seed, inertia)
        for s in ranked:   # K线族二次加分（先查族，再定 role；不再是“只展示不进分”）
            r0 = SL.query(s.get("code") or "", D)
            s["kline_obj"] = r0
            s["kline_bonus"] = _kline_bonus(r0)
            s["score"] = round(float(s.get("score") or 0) + s["kline_bonus"], 2)
        ranked.sort(key=lambda x: -x["score"])
        seen_codes = {s.get("code") for s in ranked}
        for extra in _seed_for_theme(D, t):
            if extra["code"] not in seen_codes:
                code = extra.get("code") or ""
                o = day.get(code) or {}
                extra.setdefault("pct", _pct(day, prev, code))
                extra.setdefault("amt", (o.get("amount") or 0) / 1e8)
                extra.setdefault("lhb_net", 0.0)
                extra.setdefault("lhb_net3", 0.0)
                extra.setdefault("lhb_net5", 0.0)
                extra.setdefault("lhb_days", 0)
                extra.setdefault("lhb_streak", 0)
                extra.setdefault("lhb_seat_repeat", 0)
                extra.setdefault("lhb_inst_net", 0.0)
                extra.setdefault("lhb_bonus", 0.0)
                r0 = SL.query(code, D)
                extra["kline_obj"] = r0
                extra["kline_bonus"] = _kline_bonus(r0)
                extra["score"] = round(_seed_bonus(code, seed) + extra["kline_bonus"], 2)
                extra["seed_tags"] = extra.get("seed_tags") or (seed.get(code) or {}).get("tags") or []
                ranked.append(extra)
        ranked.sort(key=lambda x: -float(x.get("score") or 0))
        cat = (ctx.get("catalysts") or {}).get(t)
        plan_theme = {"theme": t, "stage": (v["阶段"] + "·催化候选") if cat else v["阶段"],
                      "stage_mechanical": v["阶段"], "catalyst": cat,
                      "n": v["涨停家数"], "change": v["家数变化"],
                      "reason": (v.get("归因") or "").replace("**归因：**", "").strip(), "stocks": []}
        L.append(f"**{ti}. {t}**（{v['阶段']} · {v['涨停家数']}家 · 最高{v['最高板']}板）")
        if v.get("归因"):
            L.append(f"  归因：{v['归因'].replace('**归因：**','').strip()[:90]}")
        if v.get("阶段") == "高低切/扩散":
            L.append("  提示：老高标断板 + 新首板扩散；明日只看 2 板承接，不追全部首板。")
        for i, s in enumerate(ranked[:9], 1):
            code = s.get("code") or ""
            role = s.get("role") or ("龙头" if i == 1 else ("次龙头" if i == 2 else "跟风"))
            mark = " ★自选" if code in watch else ""
            lh = f" 龙虎榜净买 {s['lhb_net']:+.1f}亿" if s["lhb_net"] else ""
            fl = flow.get(code) or {}
            ftxt = ""
            if fl:
                bl = ",".join(sorted({x["ledger"] for x in fl.get("buys") or []}))
                sl = ",".join(sorted({x["ledger"] for x in fl.get("sells") or []}))
                if bl:
                    ftxt += f" | 选手买{len(fl['buys'])}笔({bl})"
                if sl:
                    ftxt += f" | 选手卖{len(fl['sells'])}笔({sl})"
            L.append(f"   **{ti}.{i} {s.get('name')}** {code}{mark}｜{role}·{s.get('board')}")
            L.append(f"      {s.get('logic')}｜成交{s['amt']:.1f}亿{lh}{ftxt}")
            r = s.get("kline_obj") or SL.query(code, D)
            g = (r or {}).get("全期") or {}
            if r:
                asof = r.get("asof") or D
                suffix = "" if asof == D else f"（asof {asof}）"
                L.append(f"      同族次日：收{g.get('次日收 P25/中/P75')} / 高{g.get('次日最高 P25/中/P75')}（n={r.get('n')}）{suffix}")
            _o = day.get(code) or {}
            plan_theme["stocks"].append({"code": code, "name": s.get("name"), "role": role,
                                         "board": s.get("board"), "seal_t": s.get("seal_t"),
                                         "why": s.get("logic"), "watch": code in watch,
                                         "pct": round(s["pct"], 2), "amount_yi": round(s["amt"], 2),
                                         "lhb_net_yi": round(s["lhb_net"], 2),
                                         "lhb_net_3d_yi": round(float(s.get("lhb_net3") or 0), 2),
                                         "lhb_net_5d_yi": round(float(s.get("lhb_net5") or 0), 2),
                                         "lhb_days_5d": int(s.get("lhb_days") or 0),
                                         "lhb_streak": int(s.get("lhb_streak") or 0),
                                         "lhb_seat_repeat": int(s.get("lhb_seat_repeat") or 0),
                                         "lhb_inst_net_yi": round(float(s.get("lhb_inst_net") or 0), 2),
                                         "lhb_bonus": round(float(s.get("lhb_bonus") or 0), 2),
                                         "kline_bonus": round(float(s.get("kline_bonus") or 0), 2),
                                         "close": round(float(_o.get("close") or 0), 2),
                                         "pre_close": round(float(prev.get(code) or _o.get("preClose") or 0), 2),
                                         "limit_up": _o.get("limitUp"),
                                         "score": round(float(s.get("score") or 0), 2),
                                         "seed_tags": s.get("seed_tags") or [],
                                         "flow": top_flow.get(code) or {},
                                         "kline_family": r.get("fam") if r else None,
                                         "kline_family_asof": r.get("asof") if r else None,
                                         "kline_family_stats": ({k: g.get(k) for k in
                                                                 ("n", "次日收 P25/中/P75", "次日最高 P25/中/P75")}
                                                                if r else None)})
        plan["themes"].append(plan_theme)
        L.append("")
    # K线族覆盖率（11/11 用户批：不能再静默全 null）
    all_rows = [s for t in plan["themes"] for s in t["stocks"]]
    have_fam = [s for s in all_rows if s.get("kline_family") is not None]
    plan["kline_family_coverage"] = {"have": len(have_fam), "total": len(all_rows),
                                     "ratio": round(len(have_fam) / len(all_rows), 3) if all_rows else 0,
                                     "note": "shape_lib 回退到 ≤D 的最近族标签；asof 见每只票"}
    # 选手动向（11/10 凌晨：用户要"为什么"，先给行为再给情境）
    L.append("")
    L.append("## 今日选手动向（按操作数排）")
    fro = sorted(flow.items(), key=lambda kv: -(len(kv[1].get("buys") or []) + len(kv[1].get("sells") or [])))[:8]
    for code, v in fro:
        nb, ns = len(v.get("buys") or []), len(v.get("sells") or [])
        if nb + ns < 2:
            continue
        bl = ",".join(sorted({x["ledger"] for x in v.get("buys") or []}))
        sl = ",".join(sorted({x["ledger"] for x in v.get("sells") or []}))
        side = "买" if nb > ns else "卖"
        L.append(f"- {v.get('name')}({code}) 买{nb}卖{ns} 主力向：{side}" + (f" | 买:{bl}" if bl else "") + (f" | 卖:{sl}" if sl else ""))
    # 排除
    L.append("")
    L.append("## 不碰")
    for t, v in sorted(life.items(), key=lambda kv: -kv[1]["涨停家数"]):
        if v["阶段"] in ("一日游", "退潮"):
            L.append(f"- {t}（{v['阶段']}）{v['涨停家数']}家 最高{v['最高板']}板")
    # 其余自选只看不动，不拿观察池凑数。
    # 用户自选基准池（86 只；LLM 卡必须从这里选，PLAN 只作补充证据）
    plan["user_watchlist"] = _user_watchlist(D, plan)
    # T-1 预判：明日参照物 / 连板 / 断板 / 炸板 / 板块弱→切换 / 演进
    plan["t1_plan"] = _t1_plan(D, plan)
    # market-skill 统一语义层：只作情境刹车，不直接改方向
    plan["market_rules"] = _market_rules(plan)
    # 结构化计划：供下一交易日 09:00 premarket_focus 复用，不让两份卡各选各的。
    out_dir = ROOT / "results" / "_live" / D
    out_dir.mkdir(parents=True, exist_ok=True)
    # 直接重跑 build 时保留上一版最终卡字段；否则 card/pool_trace 会被机械层覆盖丢失
    try:
        prev = json.loads((out_dir / "zixuan_plan.json").read_text(encoding="utf-8"))
        for k in ("card", "pool_trace", "generator", "card_count", "unique_count", "llm", "generated_at"):
            if k not in plan and k in prev:
                plan[k] = prev[k]
    except (OSError, ValueError):
        pass
    (out_dir / "zixuan_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    # 2026-11-12 用户令: 自选卡每天核销/沉淀——plan 候选记入沉淀池，并用当日行情核销前一日 picks
    try:
        import zixuan_pool as ZP
        rows = [{"code": s.get("code"), "name": s.get("name"), "theme": t.get("theme"), "role": s.get("role")}
                for t in plan.get("themes") or [] for s in t.get("stocks") or []]
        ZP.record_picks(D, rows, source="zixuan_plan")
        # 自动吸收最新一版用户自选快照（watchlist_<date>.json；没有就跳过）
        wl = sorted((ROOT / "scripts" / "services" / "liveline" / "internal").glob("watchlist_20*.json"))
        if wl:
            snap = json.loads(wl[-1].read_text(encoding="utf-8"))
            ZP.upsert(snap.get("date") or D, snap.get("items") or [], source="user_watchlist")
        ZP.verify_pending(D)
    except Exception as e:  # noqa: BLE001
        L.append("")
        L.append(f"- 自选沉淀池内部更新失败: {e!r}")
    return "\n".join(L)


ROLE_RANK = {"龙头": 0, "情绪": 1, "次龙头": 1, "断板观察": 1.5, "跟风": 2}
MAX_PER_THEME, BASE_PER_THEME, MAX_TOTAL_BASE = 7, 5, 60


def _role_rank(role):
    v = ROLE_RANK.get(str(role or ""))
    return 2.5 if v is None else v     # 未知角色显式排在跟风后，不再静默用 3


def _primary(s):
    for k in ("t1_p_up2", "score", "pct"):
        v = s.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _flow_key(s):
    f = s.get("flow") or {}
    return (int(f.get("top_buy") or 0), -int(f.get("top_sell") or 0))


def _is_hot(theme):
    stage = str(theme.get("stage") or "")
    return (int(theme.get("n") or 0) >= 8 and float(theme.get("change") or 0) > 0
            and any(k in stage for k in ("发酵", "高潮", "高低切", "扩散"))
            and "高位分歧" not in stage)


def _max_total(plan):
    return MAX_TOTAL_BASE + int((plan.get("market") or {}).get("limit_up_count", 0))


def mechanical_groups(plan):
    """机械版分组：组内 龙头→次龙头→断板观察→跟风；同级先看 top 选手净买（tie-breaker），
    再看 t1_p_up2/score/pct；全卡按 code 唯一，先出现的题材优先。"""
    rule = {"base_per_theme": BASE_PER_THEME, "hot_per_theme": MAX_PER_THEME,
            "max_total": _max_total(plan),
            "hot_if": "n>=8 and change>0 and stage in 发酵/高潮/高低切扩散 and not 高位分歧",
            "unique": "first_theme_wins", "tie_break": "flow.top_buy desc, flow.top_sell asc"}
    plan["card_rule"] = rule
    groups, seen, total = [], set(), 0
    for theme in plan.get("themes") or []:
        stocks = list(theme.get("stocks") or [])
        stocks.sort(key=lambda s: (_role_rank(s.get("role")), -_flow_key(s)[0], _flow_key(s)[1], -_primary(s)))
        take = MAX_PER_THEME if _is_hot(theme) else BASE_PER_THEME
        selected = []
        for stock in stocks:
            code = str(stock.get("code") or "")
            if not code or code in seen:
                continue
            if len(selected) >= take or total >= rule["max_total"]:
                continue
            selected.append(stock)
            seen.add(code)
            total += 1
        if selected:
            groups.append({"theme": theme.get("theme"), "stocks": selected})
    plan["card"] = [{"theme": g["theme"], "codes": [str(s.get("code")) for s in g["stocks"]],
                     "names": [s.get("name") for s in g["stocks"]]} for g in groups]
    return groups


def _allowed_map(plan):
    """plan 白名单 + 用户自选基准池（2026-11-12 用户令：自选要真正算进卡，不只是触发信号）。"""
    allowed = {str(s.get("code")): s for t in plan.get("themes") or [] for s in t.get("stocks") or []}
    for s in plan.get("user_watchlist") or []:
        c = str(s.get("code") or "")
        if c:
            allowed.setdefault(c, s)
    return allowed


def validate_groups(plan, groups):
    errs, allowed = [], _allowed_map(plan)
    seen, total = set(), 0
    if not groups:
        errs.append("空卡")
    for gi, g in enumerate(groups):
        theme = g.get("theme") or f"group{gi + 1}"
        stocks = g.get("stocks") or []
        codes = [str(s.get("code") or "") for s in stocks]
        if not codes:
            errs.append(f"{theme}: 空组")
        if len(codes) > MAX_PER_THEME:
            errs.append(f"{theme}: {len(codes)} 只 > {MAX_PER_THEME}")
        for c in codes:
            if c not in allowed:
                errs.append(f"{theme}: {c} 不在 plan 白名单")
            if c in seen:
                errs.append(f"{theme}: {c} 全卡重复")
            seen.add(c)
            total += 1
    if total > _max_total(plan):
        errs.append(f"全卡 {total} > 上限 {_max_total(plan)}")
    return errs


def _t1_notes(t1):
    """T-1 状态 → 每个序号的短标注（参照物/连板/断板/炸板/板块弱/转债）；不另起节。"""
    m = {}
    if not t1:
        return m
    refs = {str(r.get("code")) for r in (t1.get("reference") or [])}
    for state, arr in (t1.get("states") or {}).items():
        for s in arr:
            code = str(s.get("code") or "")
            if not code:
                continue
            if state == "连板接力":
                note = f"{s.get('board', 0)}板连板"
            elif state == "断板观察":
                note = f"昨{s.get('prev_board', 0)}板断板"
            elif state == "炸板观察":
                note = "炸板"
            elif state == "板块弱观察":
                note = "板块弱"
            elif state == "转债":
                note = "转债"
            else:
                note = (s.get("stage") or "").split("·")[0] or "观察"
            if code in refs:
                note = ("参照物·" + note) if note else "参照物"
            if note:
                m[code] = note
    return m


def render_card(groups, target_date, notes=None):
    notes = notes or {}
    lines = [f"# {target_date} 自选", ""]
    n = 0
    for g in groups:
        stocks = g.get("stocks") or []
        if not stocks:
            continue
        theme = str(g.get("theme") or "")
        theme = re.sub(r"（[^）]*）\s*$", "", theme).strip() or theme   # 概念名保持原名，不带题材阶段
        lines.append(f"【{theme}】")
        for s in stocks:
            n += 1
            note = notes.get(str(s.get("code")) or "")
            lines.append(f"{n}. {s.get('name') or s.get('code')}" + (f"（{note}）" if note else ""))
        lines.append("")
    lines.append("ZIXUAN_DONE")
    return "\n".join(lines)


def simple_card(plan):
    """兼容入口：机械版自选卡（序号内带 T-1 标注）。"""
    groups = mechanical_groups(plan)
    errs = validate_groups(plan, groups)
    if errs:
        raise ValueError("机械卡校验失败: " + "; ".join(errs[:8]))
    return render_card(groups, plan.get("target_date") or plan.get("date"), notes=_t1_notes(plan.get("t1_plan")))


def _llm_payload(plan):
    keys = ("code", "name", "role", "board", "seal_t", "why", "watch", "pct", "amount_yi",
            "lhb_net_yi", "lhb_net_3d_yi", "lhb_net_5d_yi", "lhb_days_5d", "lhb_streak",
            "lhb_seat_repeat", "lhb_inst_net_yi", "lhb_bonus", "kline_bonus", "close",
            "pre_close", "limit_up", "score", "seed_tags", "flow", "kline_family",
            "kline_family_asof", "kline_family_stats")
    return {
        "target_date": plan.get("target_date"),
        "market": plan.get("market"),
        "player_pool": plan.get("player_pool") or [],
        "flow_rule": plan.get("flow_rule"),
        "context": plan.get("context") or {},
        "user_watchlist": plan.get("user_watchlist") or [],
        "t1_plan": plan.get("t1_plan") or {},
        "user_review_today": _today_review_summary(str(plan.get("date"))),
        "verification": plan.get("verification"),
        "themes": [{"theme": t.get("theme"), "stage": t.get("stage"), "n": t.get("n"),
                    "change": t.get("change"), "reason": t.get("reason"),
                    "stocks": [{k: s.get(k) for k in keys} for s in (t.get("stocks") or [])]}
                   for t in (plan.get("themes") or [])],
    }


LLM_SCHEMA = {
    "type": "object", "required": ["card", "notes"],
    "properties": {
        "card": {"type": "array", "minItems": 1, "items": {
            "type": "object", "required": ["theme", "codes"],
            "properties": {"theme": {"type": "string", "minLength": 1},
                           "codes": {"type": "array", "minItems": 1, "maxItems": MAX_PER_THEME,
                                     "items": {"type": "string", "minLength": 1}}},
            "additionalProperties": False}},
        "focus": {"type": "array", "items": {
            "type": "object", "required": ["theme", "code"],
            "properties": {"theme": {"type": "string"}, "code": {"type": "string"},
                           "reason": {"type": "string"}, "buy": {"type": "string"},
                           "sell_t1": {"type": "string"}, "invalid_if": {"type": "string"},
                           "confidence": {"type": "integer", "minimum": 0, "maximum": 100}},
            "additionalProperties": False}},
        "notes": {"type": "string"},
    },
    "additionalProperties": False,
}


def _llm_prompt(plan):
    payload = json.dumps(_llm_payload(plan), ensure_ascii=False, separators=(",", ":"))
    ctx = json.dumps(plan.get("context") or {}, ensure_ascii=False, separators=(",", ":"))
    try:
        import zixuan_pool as ZP
        pool_txt = "\n".join(ZP.view(str(plan.get("date")), head=10))
    except Exception as e:  # noqa: BLE001
        pool_txt = f"（不可用: {e!r}）"
    try:
        uw_txt = json.dumps(plan.get("user_watchlist") or [], ensure_ascii=False, separators=(",", ":"))
    except Exception:  # noqa: BLE001
        uw_txt = "[]"
    try:
        t1_txt = json.dumps(plan.get("t1_plan") or {}, ensure_ascii=False, separators=(",", ":"))
    except Exception:  # noqa: BLE001
        t1_txt = "{}"
    try:
        market_txt = json.dumps(plan.get("market_rules") or [], ensure_ascii=False, separators=(",", ":"))
    except Exception:  # noqa: BLE001
        market_txt = "[]"
    review_txt = _today_review_summary(str(plan.get("date")))
    return f"""你是 A 股短线交易助手。今天是 {plan.get('date')}，收盘后为 {plan.get('target_date')} 生成自选池。

## 唯一事实源
只能使用下面 PLAN + 用户自选基准池里的 code/name；不得引入这两者之外的股票，不得编造数据。
PLAN 已包含：题材阶段/家数变化、个股角色/板高/封板时间/涨幅/成交额/强度分、
当日龙虎榜 + 近5日资金惯性（lhb_net_3d_yi / lhb_net_5d_yi / lhb_days_5d / lhb_streak / lhb_seat_repeat / lhb_inst_net_yi）、
K线族 asof 与同族次日统计（kline_family / kline_family_stats / kline_bonus）、
全期+近20日+近5日 top 选手池及其当日买卖。

## 外部情境（必须纳入，不许只看涨停家数）
{ctx}
- up_reviews / up_skills：桃哥/趋势天哥/卢本圆等 B站 UP 的复盘与 skill 沉淀，是主观层；先看他们最近怎么做/怎么看，再和题材/资金/K线对照。没有当日内容时用最近可得并注明日期，不硬编。
- tzzb_personas：top 选手的 profile/rules 沉淀，和 player_pool 当日买卖一起看；用他们的手法和近期方向，不照抄单票。
- market_evolution：必须看 T-n→T 的演进（每日涨停概况 + top 题材家数/阶段/最高板），判断发酵/高潮/分歧/退潮/高低切；不能只看 T 日一天，单日强≠延续。
- user_review：只取可进 market-skill 的规则候选 / 待观察；忽略持仓金额、已结算交易、情绪化叙述。
- taoge_concepts：用户贴的概念图，作为 md 题材的补充；概念不在 PLAN 里只记录，不编股票。
- telegraph 是辅助推演（已截到 6 条），不要让它主导；us_market/catalysts 没有就跳过，不硬编，不把纳指涨跌当唯一映射。
- 若 context.catalysts 里有某题材，card 必须覆盖该题材至少 3 只（PLAN 有候选时）。

## 用户自选基准池（86 只；card 必须从这里选）
{uw_txt}
- 这是用户手机《自选→全部》的最新快照，是本次自选卡的**选股基准池**；PLAN 用于补充题材/资金/K线证据，不替代自选。
- 用户自选里不在 PLAN 的票，code 仍可输出，theme 写「用户自选」或最接近的题材；不要为了覆盖放弱票。
- 若当日自选里没有足够强势票，card 可以少于 55 只，但要在 notes 说明。

## T-1 预判（机械层，供选卡；不是硬规则）
{t1_txt}
- 选卡时优先覆盖「明日参照物/连板接力/断板观察/板块弱→切换」里你认可的票；参照物可以不是自选（只作对照，不进卡）。
- 明日参照物是给用户 T+1 盯盘用的：卡里要能看出「明天看谁、谁断板/连板、哪个板块弱了该去另一批找机会」。

## market-skill 相关统计（统一语义层；只作情境刹车，不直接改方向）
{market_txt}
- 每条带 M/KD/KS/U 编号和 n/置信；选卡时用它避免“统计上容易亏”的情境，引用要写编号。
- 它不能替代今日题材/资金/K线证据；若与 PLAN 冲突，以 PLAN 的当日数据为主，并写清偏离依据。

## 今日复盘事实（用户 11/12，原文节选）
{review_txt[:6000]}

## 自选沉淀池（历史核销，供参考；不是硬规则）
{pool_txt}
- 用这些历史核销数字判断：哪些题材/角色/来源近 7 日命中率高、哪些持续跟踪票在走强；命中率低的来源降权，但不要为了历史命中率牺牲今日 PLAN 的资金/K线证据。

## 选卡规则（这是“自选池”，不是 3 方向行动卡）
1. card 只给概念分组 + 股票代码；每组 1~7 只，普通题材尽量 4~5 只，强势题材 5~7 只；
   目标全卡 55~65 只，但只从 PLAN + 用户自选基准池里选，不能为凑数放弱票。
2. 每个 PLAN 里有候选的题材都要覆盖；字辈组（yang/bai/jiu/东方/阳光/太阳等）与 AI 应用等催化题材是一等候选组，不得整组省略。
3. 龙头/次龙头优先；跟风里若有龙虎榜资金惯性（连续净买、上榜天数多、同一席位跨日重复）或 K线族次日统计支持的，也保留。
4. 资金惯性：优先 lhb_net_3d > 0 且 lhb_days_5d ≥ 2、lhb_streak ≥ 2、lhb_seat_repeat ≥ 1 的票；
   持续净卖（lhb_net_3d < 0）或 K线族次日收中位为负的降权，但不必全删。
5. K线族：kline_family_stats 的“次日最高/次日收 P25/中/P75”越高越优先；样本 n<100 只当参考，不硬套。
6. 10cm/20cm 不直接按涨幅横比；用 role、板高、K线族、资金惯性、选手流水综合判断。
7. 同级（同 role）可用 player_pool 的当日买卖做 tie-breaker；最终选择由你决定。
8. 另给 focus：2~3 个方向、每个 1~2 只，写买点、T+1 卖点、失效位、置信度（0~100）；focus 不进卡。

## 输出
只输出一个 ```json 代码块，不要解释；最后一行只写 ZIXUAN_JSON_DONE。
JSON 结构：
{{"card":[{{"theme":"概念名","codes":["605488"]}}],
 "focus":[{{"theme":"概念名","code":"605488","reason":"...","buy":"...","sell_t1":"...","invalid_if":"...","confidence":60}}],
 "notes":"不自信点/失效条件"}}

PLAN:
{payload}
"""


def _token_to_code(plan, token):
    allowed = _allowed_map(plan)
    token = str(token or "").strip()
    if token in allowed:
        return token
    name_map = {str(s.get("name")): str(s.get("code")) for s in allowed.values()}
    if token in name_map:
        return name_map[token]
    m = re.search(r"\d{6}", token)
    if m and m.group(0) in allowed:
        return m.group(0)
    return None


def llm_groups(plan, obj):
    allowed = _allowed_map(plan)
    by_theme, order, seen, dropped = {}, [], set(), []
    for g in (obj.get("card") or []):
        theme = _norm_theme(g.get("theme") or "未分组")
        if theme not in by_theme:
            by_theme[theme] = []
            order.append(theme)
        for tok in (g.get("codes") or []):
            code = _token_to_code(plan, tok)
            if not code:
                dropped.append(str(tok))
                continue
            if code in seen:
                dropped.append(f"dup:{code}")
                continue
            seen.add(code)
            by_theme[theme].append(allowed[code])
            if len(by_theme[theme]) >= MAX_PER_THEME:
                break
    groups = [{"theme": t, "stocks": by_theme[t]} for t in order if by_theme[t]]
    return groups, dropped


def llm_card(plan, timeout=900):
    """单源 plan → LLM 结构化 JSON → 代码渲染/校验。失败返回 (None, meta)，由调用方回退机械卡。"""
    try:
        from claude_call import call, LEAN_ARGS
    except Exception as e:   # noqa: BLE001
        return None, {"ok": False, "errors": [f"claude_call import: {e!r}"], "cost_usd": 0}
    D = plan.get("date") or plan.get("target_date")
    tag = f"zixuan-llm-{D}-{dt.datetime.now():%H%M%S}"
    prompt = _llm_prompt(plan)
    try:
        out_dir0 = ROOT / "results" / "_live" / str(D)
        out_dir0.mkdir(parents=True, exist_ok=True)
        (out_dir0 / "zixuan_prompt.md").write_text(prompt, encoding="utf-8")
    except OSError:
        pass
    r = call(prompt, tag=tag, permission="default", timeout=timeout,
             sentinels=["ZIXUAN_JSON_DONE"], require_sentinels=True, json_schema=LLM_SCHEMA,
             extra_args=LEAN_ARGS, log_cost=True)
    meta = {"ok": bool(r.ok), "errors": list(r.errors), "cost_usd": r.cost_usd,
            "duration_s": round(r.duration_s, 1), "session_id": r.session_id, "tag": tag}
    out_dir = ROOT / "results" / "_live" / str(D)
    out_dir.mkdir(parents=True, exist_ok=True)
    if r.result:
        (out_dir / "zixuan_llm_raw.md").write_text(r.result, encoding="utf-8")
    if isinstance(r.parsed, dict):
        (out_dir / "zixuan_llm.json").write_text(json.dumps(r.parsed, ensure_ascii=False, indent=1), encoding="utf-8")
        groups, dropped = llm_groups(plan, r.parsed)
        errs = validate_groups(plan, groups)
        meta["dropped"] = dropped
        meta["errors"] += errs
        if not errs:
            meta["ok"] = True
            return groups, meta
    return None, meta


def finalize(plan, groups, generator, meta=None):
    errs = validate_groups(plan, groups)
    if errs:
        raise ValueError("卡校验失败: " + "; ".join(errs[:8]))
    txt = render_card(groups, plan.get("target_date") or plan.get("date"),
                      notes=_t1_notes(plan.get("t1_plan")))
    # 2026-11-12 用户令: 卡格式=概念+序号，T-1 观察写在序号内（参照物也在原概念里），不另起节。
    plan["card"] = [{"theme": g["theme"], "codes": [str(s.get("code")) for s in g["stocks"]],
                     "names": [s.get("name") for s in g["stocks"]]} for g in groups]
    # 2026-11-12 用户令: 卡级核销——最终卡（不是 plan 候选）单独记 source=zixuan_card；次日 verify_pending 核销
    try:
        import zixuan_pool as ZP
        rows = [{"code": s.get("code"), "name": s.get("name"), "theme": g.get("theme"), "role": s.get("role")}
                for g in groups for s in (g.get("stocks") or [])]
        ZP.record_picks(str(plan.get("date")), rows, source="zixuan_card")
        pool = ZP.load()
        items = pool.get("items") or {}
        codes = [str(s.get("code")) for g in groups for s in (g.get("stocks") or [])]
        hist = [(items.get(c) or {}).get("stats") or {} for c in codes]
        hp = sum((st.get("picks") or 0) for st in hist)
        hh = sum((st.get("hits") or 0) for st in hist)
        plan["pool_trace"] = {
            "card": len(codes),
            "with_history": sum(1 for st in hist if (st.get("picks") or 0) > 0),
            "hist_picks": hp, "hist_hits": hh,
            "persistent": sum(1 for c in codes if ((items.get(c) or {}).get("seen_days") or 0) >= 3),
            "hit_rate": round(100 * hh / hp, 1) if hp else None,
        }
    except Exception as e:  # noqa: BLE001
        plan["pool_trace"] = {"error": repr(e)}
    plan["generator"] = generator
    plan["card_count"] = sum(len(g["stocks"]) for g in groups)
    plan["unique_count"] = len({str(s.get("code")) for g in groups for s in g["stocks"]})
    plan["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
    if meta:
        plan["llm"] = meta
    out_dir = ROOT / "results" / "_live" / str(plan.get("date"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "zixuan_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "zixuan_card.md").write_text(txt, encoding="utf-8")
    (out_dir / "zixuan_pipeline.md").write_text(txt, encoding="utf-8")   # 兼容旧名；新名以 zixuan_card.md 为准
    sf = out_dir / "zixuan_state.json"
    try:
        st = json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    st.update({"mode": "llm" if str(generator).startswith("llm") else "mechanical",
               "generator": generator, "corrected_at": dt.datetime.now().isoformat(timespec="seconds"),
               "card_count": plan["card_count"], "unique_count": plan["unique_count"],
               "card_file": "zixuan_card.md"})
    if meta:
        st["llm"] = meta
    sf.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return txt


def _norm_theme(t):
    t = str(t or "").strip()
    return "AI 应用" if t.replace(" ", "") == "AI应用" else t


def merge_groups(plan, mech, llm):
    """LLM 决定每个题材选谁/选几只；LLM 没提的题材用机械组补齐（不让 LLM 把字辈组整体丢掉）。
    同一只票仍全卡唯一；LLM 已选题材也会用机械组补足到 5/7 只。"""
    by_theme = {_norm_theme(g.get("theme")): g for g in (llm or [])}
    plan_theme = {_norm_theme(t.get("theme")): t for t in (plan.get("themes") or [])}
    out, seen = [], set()
    for mg in mech:
        theme = _norm_theme(mg.get("theme"))
        llm_g = by_theme.get(theme) or {}
        llm_stocks = list(llm_g.get("stocks") or [])
        llm_codes = {str(s.get("code") or "") for s in llm_stocks}
        stocks = llm_stocks + [s for s in (mg.get("stocks") or [])
                               if str(s.get("code") or "") not in llm_codes]
        take = MAX_PER_THEME if _is_hot(plan_theme.get(theme) or {}) else BASE_PER_THEME
        sel = []
        for s in stocks:
            c = str(s.get("code") or "")
            if not c or c in seen:
                continue
            sel.append(s)
            seen.add(c)
            if len(sel) >= take:
                break
        if sel:
            out.append({"theme": theme, "stocks": sel})
    have = {g.get("theme") for g in out}
    for lg in (llm or []):
        if lg.get("theme") in have:
            continue
        stocks = [s for s in (lg.get("stocks") or []) if str(s.get("code") or "") not in seen]
        if stocks:
            out.append({"theme": lg.get("theme"), "stocks": stocks[:MAX_PER_THEME]})
            seen.update(str(s.get("code")) for s in stocks[:MAX_PER_THEME])
    return out


def generate_card_text(D, use_llm=False, plan=None, timeout=900):
    if plan is None:
        p = ROOT / "results" / "_live" / D / "zixuan_plan.json"
        if p.exists():
            plan = json.loads(p.read_text(encoding="utf-8"))
        else:
            build(D)
            plan = json.loads(p.read_text(encoding="utf-8"))
    meta = {}
    if use_llm:
        llm_g, meta = llm_card(plan, timeout=timeout)
        if llm_g is not None:
            meta["llm_card"] = [{"theme": g["theme"], "codes": [str(s.get("code")) for s in g["stocks"]]}
                                for g in llm_g]
            meta["llm_card_count"] = sum(len(g["stocks"]) for g in llm_g)
            if meta["llm_card_count"] >= 45:
                groups, generator = llm_g, "llm"          # LLM 已给出足够宽的全池，尊重它的取舍
            else:
                groups = merge_groups(plan, mechanical_groups(plan), llm_g)
                generator = "llm+mechanical"              # LLM 只给窄卡时，代码补足题材/宽度
        else:
            groups = mechanical_groups(plan)
            generator = "mechanical-fallback"
    else:
        groups = mechanical_groups(plan)
        generator = "mechanical"
    return finalize(plan, groups, generator, meta), meta, plan


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--llm", action="store_true", help="调 LLM 做结构化最终选择；失败回退机械卡")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args()
    build(a.date)
    p = ROOT / "results" / "_live" / a.date / "zixuan_plan.json"
    plan = json.loads(p.read_text(encoding="utf-8"))
    txt, meta, plan = generate_card_text(a.date, use_llm=a.llm, plan=plan, timeout=a.timeout)
    print(txt)
    print(f"CARD_OK {plan['card_count']} unique={plan['unique_count']} generator={plan['generator']}")
    if meta and meta.get("errors"):
        print("LLM_WARN " + "; ".join(str(x) for x in meta["errors"][:8]))
    if a.push:
        sys.path.insert(0, str(ROOT / "scripts" / "utils" / "hermes"))
        import wx_send
        r = wx_send.send(txt, src="zixuan_card", wait=300, verbose=True, force=True)
        print("PUSH", r)
        if r != "ok":
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
