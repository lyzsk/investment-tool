# -*- coding: utf-8 -*-
"""chain_steps.py — 旧模拟盘链的兼容入口。

共享事实/人格/分钟线已迁到 chain/common.py；02→06 run/replay/main 保留在本文件。
新 liveline 代码请直接用 common；paperline 新代码请走 paperline/chain.py。
"""
from common import *  # noqa: F401,F403  兼容旧调用方；共享 LAST_FEATS/LAST_ROWS 等同一对象


def prefix(skill):
    d = ROOT / "skills" / f"{skill}-skill" / "persona"
    rules = d / "rules.md"
    body = [f"你是 {skill} 导师的模拟盘决策链里的一步(A 股, 模拟账 10 万起步)。下面是导师画像、规则索引{'、规则全文' if rules.exists() and rules.stat().st_size <= RULES_INLINE_MAX else ''}。"
            "判断以这些为准, 引用规则写编号; 风格跟导师走(拟人), 教训可以让你偏离导师但要写理由。所有输出用中文。材料已经全部给你, 不要说要读文件, 不要编造材料里没有的数字。",
            "# 导师画像 profile.md\n" + rd(d / "profile.md"), "# 规则索引 rules_index.md\n" + rd(d / "rules_index.md")]
    if rules.exists() and rules.stat().st_size <= RULES_INLINE_MAX:
        body.append("# 规则全文 rules.md\n" + rd(rules))
    return "\n\n".join(body)


ASK = {
    "02": """【第 02 步 市况】写本时点的市况段(篇幅不限, 按需要写; 10/21 晚用户定不定死字数): 状态 / 态度(偏多 / 中性 / 偏空) / 最多 3 个方向 / 和上一版比变了什么 / 3~4 条证据(必须引用 01 里开盘实况的机械判定或指数数字) / 多日展望(按 01 给的天数) / 开盘至今情景解读(竞价结果、开盘情景兑现了哪个、翻转序列、指数与主线走势, 你自己判断写多少)。
机械判定和你的结论不一致时写理由。最后给 ```json {"state": "...", "attitude": "偏多|中性|偏空", "directions": ["..."], "changed": "...", "horizon_days": N, "mismatch": "无|理由"}""",
    "03b": """【第 03 步 多方】你是多方。基于 01 事实和 02 市况, 为"现在该积极做"写恰好 3 条论点, 每条引用一个 01 里的具体数字(写出数字)或一个规则编号。不写空话。
最后 ```json {"score": 0~100(多方把握), "args": [{"claim": "...", "cite": "..."}], "key_risk": "多方最怕什么"}""",
    "03r": """【第 03 步 空方】你是空方。基于 01 事实和 02 市况, 为"现在该收缩 / 不动 / 减仓"写恰好 3 条论点, 每条引用一个 01 里的具体数字(写出数字)或一个规则编号。不写空话。
最后 ```json {"score": 0~100(空方把握), "args": [{"claim": "...", "cite": "..."}], "key_risk": "空方最怕什么"}""",
    "04": """【第 04 步 选票】只能从 01 候选池里选(写行号)。目标是像导师一样赚钱且稳: 先看材料里「本导师各打法的真实战绩」和「当前候选 ↔ 导师历史上最像的买点」——优先导师历史上赚钱的打法和位置, 导师自己都亏钱的打法(5 日均收益为负、胜率低)要写理由才做。对每只持仓给动作(持有 / 加 / 减 / 清), 新开仓按导师节奏和能力圈(空仓 10 万时要建仓, 不要因为"没候选"空着)。
每只写: 目标仓位% / 打法(打板 / 低吸 / 半路 / 趋势 / 做T…) / 理由(引用池里的盘中特征数字 + 规则编号) / 权衡了多空哪条。篇幅 300~600 字。
最后 ```json {"picks": [{"row": 行号, "code": "...", "action": "建|加|减|清|持有|观望", "target_pct": 数字, "play": "...", "why": "...", "rules": ["编号"]}], "cash_pct": 数字}""",
    "05": """【第 05 步 风控】(10/21 晚用户定: 05 只管两项; 拟人度 / 单票仓位由 06 的五维拟人自检管; 交易规则类硬拦——方向 / 涨跌停 / 股数 / T+1 / 现金——由脚本最后做, 你都不用管)
对 04 的选票判断两项, 每项一句话并给结论:
① 过度交易: 今天已成交几笔、和导师日均出手比(看下面的统计), 本轮还该不该新开、最多新开几笔
② 当日亏损: 今天模拟账盈亏多少(看下面的统计), 要不要收手 / 暂停新买(卖出和减仓不受限)
最后 ```json {"checks": [{"item": "过度交易|当日亏损", "verdict": "放行|限制|拦", "why": "..."}], "max_new_trades": 本轮最多新开几笔(整数, 不限写 -1), "pause_buy": true|false}""",
    "06": """【第 06 步 终裁】把 04 的选票按 05 的限制落成执行器规则。执行器每 3 秒读盘口, 只按你写的规则机械成交; 出区间 / 有成交 / 市况翻转 / 心跳到点才会再叫整条链。
策略要覆盖"涨了怎么办 / 跌了怎么办"两头。(旧链踩过的坑, 10/21 晚并入) 这是模拟盘, 没有用户: 不许把任何决定交给用户 / 待确认; 不动也要在 view 里写清为什么不动; 维持上一版的单就原样写回(价格 / 数量 / 方向不变), 不要换锚重下。先写规则, 再写五维拟人自检(持股只数 / 单票仓位 / 开仓时段 / 持有期 / 能力圈, 每维一句: 像 / 不像 + 不像的理由或已改写), 再写下一轮预期和失效条件。
硬约束: BUY 只能 op "<=", SELL 只能 op ">="(限价思路); px 在涨跌停之间; qty 为 100 的整数倍(卖出可等于全部可卖); 同一只票所有 BUY 合计不超过现金, SELL 合计不超过今天可卖; band = 出了就重新叫链的价格区间(一般 ±0.5~1.5 倍日振幅); 只能写候选池里的代码。
{auction}
rest_of_day: 你判断今天剩下的时间不会再主动操作了(例: 已满仓或接近满仓、按导师节奏今天已做完、只等明天处理), 就写 stop=true 并写理由——之后执行器只按你挂的规则机械成交, 不再因心跳 / 出区间 / 翻转叫你(固定时刻的版本和本链成交照样会叫); 还要看盘就写 false。
最后只要一个 ```json {{"view": "一句话: 现在怎么打、为什么(引规则编号)", "codes": [{{"code": "...", "name": "...", "band": [下沿, 上沿], "rules": [{{"id": "r1", "side": "BUY|SELL", "op": "<=|>=", "px": 价格, "qty": 股数, {auc_field}"why": "规则编号+理由"}}]}}], "next": "下一轮预期", "invalid": "失效条件", "rest_of_day": {{"stop": true|false, "why": "..."}}, "mimic": "五维自检一句话汇总", "valid_until": "HH:MM"}}""",
}


def run(skill, D, at, why, state, strategy, fired, quotes, facts, open_text, prev02, out_dir, live=True, budget=CHAIN_BUDGET, effort="low", step_scale=1.0, pre01=None, tag_skill=None, tool_mode=False, model=None):
    """返回 (strategy 或 None, 花费美元, timing dict)。strategy 和 exec_base 现有格式一致, 外加 next / invalid / mimic / chain 字段"""
    t0 = time.time()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    T = {"start": dt.datetime.now().strftime("%H:%M:%S"), "at": at, "why": why, "steps": {}}
    # pre01: 调用方已建好的 01(正式链和 high 陪跑链共用同一份快照, 10/21 晚 ★10 实验 1)
    f01, P, px, nav = pre01 if pre01 else build_01(skill, D, at, why, state, strategy, fired, quotes, facts, open_text, prev02, live)
    (out / "01_facts.md").write_text(f01, encoding="utf-8")
    T["steps"]["01"] = {"secs": round(time.time() - t0, 1), "pool": len(P), "chars": len(f01)}
    nm = names(D)
    pool_names = [nm.get(c) for c in P if nm.get(c)]
    cited = cited_ids(skill, strategy, [prev02])
    stable, var, pinfo = persona(skill, cited, pool_names, list(P))
    # 10/21 晚用户定: skills / 07 复盘 / md 原文 / 今日更早版本推理 / 拓扑 —— 脚本按本次涉及的票和规则编号检索, 摘相关段落附上(零 token)
    try:
        import chain_lookup as LK
        live_dir = out.parent.parent if out.parent.name == "versions" else None
        vdone = sorted(d.name for d in (live_dir / "versions").glob("*") if d.is_dir() and (d / "06_final.md").exists()) if live_dir else []
        focus = list(dict.fromkeys([*state.get("positions", {}), *[str(x.get("code")) for x in (strategy or {}).get("codes") or []],
                                    *[c for c, src_ in P.items() if src_ in ("持仓", "上一版策略", "导师本人")]]))[:12]
        pk = LK.auto_pack(skill, D, focus, [nm.get(c) for c in focus], cited, live_dir=live_dir, skip_ver=vdone[-1] if vdone else None,
                           feats={c: LAST_FEATS[c] for c in list(dict.fromkeys([*focus, *P]))[:8] if c in LAST_FEATS})
        var = var + "\n\n" + pk
        pinfo["lookup_kb"] = round(len(pk.encode()) / 1024, 1)
    except Exception as e:   # noqa: BLE001
        pinfo["lookup_err"] = repr(e)[:120]
    T["steps"]["01"]["persona"] = {**pinfo, "stable_kb": round(len(stable.encode()) / 1024, 1), "var_kb": round(len(var.encode()) / 1024, 1), "cited": cited}
    (out / "01_persona.md").write_text(f"{stable}\n\n{var}", encoding="utf-8")
    # 缓存断点: 常驻块(画像摘要 / 目录 / 规则索引 / 指纹, 一天不变) → 按需原文 + 01 事实(本次触发内 6 次调用共用)
    sysb = [(stable, "5m"), var, (f01, "5m")]
    cost = 0.0

    def left():
        return budget - (time.time() - t0)

    def sc(k):   # 测试用: 按倍数放大每步 max_tokens 与时限(effort=high 时思考更多, 不放大会撞上限)
        return int(STEP[k][0] * step_scale), STEP[k][1] * step_scale

    tools_ = None
    if tool_mode:   # 对照变体 C(@toolcall): 模型可以自己调 lookup 查料, 每步最多 2 次
        import chain_lookup as LK2
        _ld = out.parent.parent if out.parent.name == "versions" else None
        tools_ = {"defs": [LK2.TOOL], "max_calls": 2,
                  "run": lambda name, args: LK2.lookup(skill, D, _ld, (args or {}).get("query"), (args or {}).get("source") or "all")}

    def call(step, user, mt, lim, own=False, floor=0, eff=None):
        """own=True: 本步用自己的时限, 不和整条预算抢(10/21 晚: 05)"""
        dl = lim if own else max(floor, min(lim, max(5, left() - 5)))   # floor: 本步保底秒数(10/22: 06 保底 60 秒, 关键节点不被前面卡死饿死)
        r = API.stream(system=sysb, user=user, tools=tools_, model=model, tag=f"se-chain-{tag_skill or skill}-{'shadow-' if str(why).startswith('(影子)') else ''}{eff or effort}-{step}", max_tokens=mt, effort=eff or effort, deadline_s=dl,
                       first_byte_s=FIRST_BYTE.get(step[:2]))
        T["steps"][step] = {"secs": r.secs, "ttft": r.ttft, "first_ev": r.first_ev, "gate_wait": r.gate_wait, "stuck_retry": r.stuck_retry, "ok": r.ok, "out": (r.usage or {}).get("output_tokens"), "cache_read": (r.usage or {}).get("cache_read_input_tokens"),
                            "cache_write": (r.usage or {}).get("cache_creation_input_tokens"), "usd": r.cost_usd, "err": r.error[:120]}
        (out / f"{step}.md").write_text(r.text or f"(失败: {r.error})", encoding="utf-8")
        return r

    # 02
    r2 = call("02_market", ASK["02"], *sc("02"))
    cost += r2.cost_usd
    m02 = r2.text if r2.ok else f"(02 失败, 降级用机械市况)\n{open_text}"
    # 03 多 ∥ 空
    u3 = f"## 本次 02 市况\n{m02}\n\n"
    with cf.ThreadPoolExecutor(2) as ex:
        fb, fr = ex.submit(call, "03_bull", u3 + ASK["03b"], *sc("03")), ex.submit(call, "03_bear", u3 + ASK["03r"], *sc("03"))
        rb, rr = fb.result(), fr.result()
    cost += rb.cost_usd + rr.cost_usd
    sb, sr = (rb.json or {}).get("score"), (rr.json or {}).get("score")
    div = abs((sb or 50) - (sr or 50))
    d03 = (f"## 03 多方(把握 {sb})\n{rb.text if rb.ok else '(多方失败)'}\n\n## 03 空方(把握 {sr})\n{rr.text if rr.ok else '(空方失败)'}\n\n分歧度 {div}"
           if (rb.ok or rr.ok) else "(03 两边都失败, 本次无辩论)")
    # 04
    r4 = call("04_pick", f"## 02 市况\n{m02}\n\n{d03}\n\n" + ASK["04"], *sc("04"))
    cost += r4.cost_usd
    if not r4.ok and len(r4.text or "") >= 400 and not r4.error.startswith("卡死"):   # 10/22 用户令: 写了大半被时限掐断 / 没写 json 块 ≠ 系统错, 用已写的部分接着走(04 正文就是给 06 读的)
        r4.ok = True
        T["steps"]["04_pick"]["salvaged"] = f"部分输出 {len(r4.text)} 字照用({r4.error[:40]})"
    if not r4.ok:
        T["result"] = "04 失败, 本次作废沿用上一版"
        T["total"] = round(time.time() - t0, 1)
        (out / "timing.json").write_text(json.dumps(T, ensure_ascii=False, indent=1), encoding="utf-8")
        return None, cost, T
    # 05
    stats = mimic_stats(skill, D, state, px)
    # 10/21 晚用户定: 05 永远跑、用自己的时限; 超时 / 失败 → 直接放行(不重试、不作废、不用脚本凑), 06 补判 05 里它没覆盖的两项
    r5 = call("05_risk", f"## 04 选票\n{r4.text}\n\n## 拟人统计(脚本)\n{stats}\n\n" + ASK["05"], *sc("05"), own=True)
    cost += r5.cost_usd
    if r5.ok:
        d05 = r5.text
    else:
        T["steps"]["05_risk"]["passed"] = "05 超时 / 失败放行, 06 补判过度交易与当日亏损"
        d05 = ("(05 本次超时未判, 已放行。请你在写规则之前先各写一句: ① 过度交易——今天已成交笔数和导师日均出手比, 要不要少做;"
               " ② 当日亏损——今天盈亏多少, 要不要收手。拟人度和单票仓位照你的五维自检。)\n" + stats)
    # 06
    pre = at < "09:25:00"
    a06 = ASK["06"].format(auction="现在是集合竞价阶段: 想在 09:25 竞价成交的规则加 \"auction\": true(按 09:25 撮合价一次成交: 买价 ≥ 撮合价 / 卖价 ≤ 撮合价), 没加的规则 09:30 起才生效。" if pre else "",
                           auc_field='"auction": true|false, ' if pre else "")
    u6 = f"## 02 市况\n{m02}\n\n## 04 选票\n{r4.text}\n\n## 05 风控\n{d05}\n\n" + a06
    r6 = call("06_final", u6, *sc("06"), floor=60)
    cost += r6.cost_usd
    # 10/22 用户令(06 失败分原因): ①写了但没写完(时限掐断 / 没出 json 块) → 不作废: 已写部分里有完整 json 就照用, 没有就让它按草稿立刻收尾出 json ②卡死 / API 报错(一个字没有) → 才作废重试
    if not r6.ok and r6.text:
        j6 = API.last_json(r6.text)
        if isinstance(j6, dict) and j6.get("codes") is not None:
            r6.json, r6.ok = j6, True
            T["steps"]["06_final"]["salvaged"] = "截断前已写出完整 json, 照用"
        elif len(r6.text) >= 200:
            n6 = len(r6.text)
            rf = call("06_finish", u6 + f"\n\n## 你上一轮已写的草稿(时限到被截断, 没写完)\n{r6.text[-6000:]}\n\n**现在只做一件事: 按草稿已有的结论, 立刻输出最终 ```json 块(字段同上面要求), 不要再分析, json 之外最多 3 句话。**",
                      *sc("06"), own=True, eff="low")   # 收尾只是照草稿誊 json, 用 low 求快(不是 low 实验)
            cost += rf.cost_usd
            if rf.ok and isinstance(rf.json, dict) and rf.json.get("codes") is not None:
                r6 = rf
                T["steps"]["06_final"]["salvaged"] = f"草稿 {n6} 字 → 06_finish 收尾出 json"
    T["total"] = round(time.time() - t0, 1)
    T["usd"] = round(cost, 4)
    s = None
    if r6.ok and isinstance(r6.json, dict) and r6.json.get("codes") is not None:
        s = r6.json
        s["chain"] = {"02": r2.json, "03": {"bull": sb, "bear": sr, "div": div}, "04": r4.json, "05": (r5.json if r5 is not None else None)}
        T["result"] = "ok"
    else:
        T["result"] = f"06 失败({r6.error}), 本次作废沿用上一版" + ("(卡死 / API 错, 无草稿可收尾)" if not r6.text else "(收尾也没出 json)")
    for k, r in (("02_market", r2), ("03_bull", rb), ("03_bear", rr), ("04_pick", r4), ("05_risk", r5), ("06_final", r6)):
        if r is not None and r.json is not None:
            (out / f"{k}.json").write_text(json.dumps(r.json, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "timing.json").write_text(json.dumps(T, ensure_ascii=False, indent=1), encoding="utf-8")
    return s, cost, T


# ---------------- 离线回放(测耗时 / 看质量) ----------------
def replay(skill, D, at, why, effort):
    base = ROOT / "results" / "_live" / D / f"se_{skill}"
    stj = jl(base / "state.json", {}) or {}
    start = stj.get("start") or {"cash": 100000.0, "positions": {}}
    state = {"cash": float(start.get("cash") or 0), "positions": json.loads(json.dumps(start.get("positions") or {})), "trades": []}
    for t in stj.get("trades") or []:   # 起点 + 回放时刻之前的成交 = 当时的账
        if t["t"] >= at:
            continue
        p = state["positions"].setdefault(t["code"], {"qty": 0, "cost": t["px"], "sellable": 0})
        amt = t["px"] * t["qty"]
        if t["side"] == "BUY":
            p["cost"] = ((p.get("cost") or 0) * p["qty"] + amt) / (p["qty"] + t["qty"])
            p["qty"] += t["qty"]
            state["cash"] -= amt + (t.get("fee") or 0)
        else:
            p["qty"] -= t["qty"]
            p["sellable"] = max(0, p.get("sellable", 0) - t["qty"])
            state["cash"] += amt - (t.get("fee") or 0)
            if p["qty"] <= 0:
                state["positions"].pop(t["code"])
        state["trades"].append(t)
    vs = [f for f in sorted((base / "strategies").glob("*.json")) if f.name[3:7] <= at.replace(":", "")[:4]]
    sj = jl(vs[-1], {}) if vs else {}
    strategy, fired = (sj or {}).get("strategy"), set((sj or {}).get("fired") or [])
    facts = rd(base / "facts.txt")
    import exec_base as E
    o = jl(MKT / D / "open_live.json", {}) or {}
    J = [j for j in o.get("judgments") or [] if j.get("t", "") <= at.replace(":", "")[:4]]
    open_text = (f"最新判定 {J[-1].get('t')}: {J[-1].get('label')}(分 {J[-1].get('score')})\n" + "\n".join(f"- {x}" for x in J[-1].get("factors") or [])) if J else "(开盘实况还没出判定)"
    out = ROOT / "results" / "inv-stock" / "paper" / "chain_replay" / D / skill / at.replace(":", "")
    s, cost, T = run(skill, D, at, why, state, strategy, fired, {}, facts, open_text, None, out, live=False, effort=effort)
    if s:
        s2, dropped = E.SE.check(type("X", (), {"state": state, "D": D, "codes": lambda self=None: list(state["positions"]), "facts_codes": lambda self=None: set(re.findall(r"\d{6}", rd(out / "01_facts.md")))})(), s)
        T["dropped"] = dropped
        (out / "timing.json").write_text(json.dumps(T, ensure_ascii=False, indent=1), encoding="utf-8")
    return T, out


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--at", required=True, help="HH:MM:SS 回放时刻")
    ap.add_argument("--why", default="离线回放")
    ap.add_argument("--effort", default="low")
    a = ap.parse_args()
    T, out = replay(a.skill, a.date, a.at, a.why, a.effort)
    print(json.dumps({k: v for k, v in T.items() if k != "why"}, ensure_ascii=False))
    print("落盘:", out)


if __name__ == "__main__":
    main()
