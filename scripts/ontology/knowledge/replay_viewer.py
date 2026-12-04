# -*- coding: utf-8 -*-
"""原 paper viewer 的统一 replay_viewer：继承原模板/BS画法，增加日期与公共情境。"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from store import KnowledgeStore
from context_pack import get_context_pack

ROOT = Path(__file__).resolve().parents[3]
TPL = ROOT / "scripts" / "paperline" / "viewer_tpl.html"


def knowledge_for(store, day):
    """回看页是事后视角：用 day+1 23:59 作为截止，才能看到当晚 22:00 后生成的情境
    (available_at 可能到次日 00:39，例如 topology)。盘中消费者仍用各自的精确时刻。"""
    out = {}
    at = f"{(dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()}T23:59:59"
    for c in store.all("context_snapshot"):
        # as_of 可能是次日(信息齐全时刻)，按 context_id 里的情境日选；兼容 adapters 旧格式 "<day>:<code>"
        if c["context_id"].startswith((f"ctx:{day}:", f"{day}:")):
            out[c["subject"]] = get_context_pack(store, c["subject"], at, purpose="viewer", budget="full")
    return out


def mentor_selection(day):
    """盘前选人名单(10/25 用户定: 近20日≥10% 且日均≥0.2%, 按日均收益排序)。
    有当天产物直接读；没有就现算(零 token, 只读净值库)；算不出返回 None。"""
    sys.path.insert(0, str(ROOT / "scripts" / "paperline" / "tools"))
    try:
        import mentor_select as MS
    except Exception:   # noqa: BLE001
        return None
    s = MS.load(day)
    if s and s.get("ranked"):
        return s
    try:
        return MS.select(day)
    except Exception:   # noqa: BLE001
        return None


def _consult_id(day, skill, code, question):
    return hashlib.sha1(f"{day}|{skill}|{code}|{question}".encode("utf-8")).hexdigest()[:16]


def _stage_files(d, gz=lambda x: x):
    """把一次咨询目录里的 01/02/03/04/06 + 每步原文/失败原因全部交给 viewer。
    11/5 用户令: 不再有 fast 模式，只有 slow 完整版 02→03→04→06。
    历史目录仍可能带 fast.json；新目录缺 fast 不算缺文件，缺的是 slow03/04/06 才报。"""
    files, steps = {}, []
    legacy_fast = (d / "fast.json").exists() or (d / "fast.recovered.json").exists()
    expect = () if legacy_fast else ("slow03", "slow04", "slow06")
    for name in ("fast", "slow03", "slow04", "slow06", "slow"):
        jf = d / f"{name}.json"
        rc = d / f"{name}.recovered.json"
        ff = d / f"{name}.failed.json"
        rf = d / f"{name}.raw.md"
        if jf.exists():
            steps.append({"name": name, "ok": True, "usd": 0, "secs": None, "err": ""})
            files[f"{name}.json"] = gz(jf.read_text(encoding="utf-8", errors="replace"))
        elif rc.exists():
            steps.append({"name": name, "ok": True, "usd": 0, "secs": None, "err": "recovered_from raw"})
            files[f"{name}.recovered.json"] = gz(rc.read_text(encoding="utf-8", errors="replace"))
        elif ff.exists():
            try:
                doc = json.loads(ff.read_text(encoding="utf-8"))
                err = doc.get("error") or "失败"
            except ValueError:
                err = "失败(错误文件损坏)"
            steps.append({"name": name, "ok": False, "usd": 0, "secs": None, "err": str(err)[:300]})
            files[f"{name}.failed.json"] = gz(ff.read_text(encoding="utf-8", errors="replace"))
        elif name in expect:
            steps.append({"name": name, "ok": False, "usd": 0, "secs": None, "err": "缺文件(未跑或失败未留档)"})
        if rf.exists():
            files[f"{name}.raw.md"] = gz(rf.read_text(encoding="utf-8", errors="replace"))
    for fn in ("01_facts.md", "02.md", "03.md", "04.md", "06.md", "fast.md", "slow.md", "slow_partial.json"):
        f = d / fn
        if f.exists() and fn not in files:
            files[fn] = gz(f.read_text(encoding="utf-8", errors="replace"))
    return steps, files


def consult_books(data, day, live_root=None):
    """v2 按需咨询 + 预设触发进原账本导航：成功/失败/原始返回都收，缺步骤不伪造。
    orders 只是候选建议，不是成交；导师真人/用户BS由模板按 DATA.mentor[skill]/DATA.user 画。"""
    sys.path.insert(0, str(ROOT / "scripts" / "paperline"))
    import viewer as V
    base = Path(live_root) if live_root else ROOT / "results" / "_live" / day / "consult"
    out = []
    if base.exists():
        for d in sorted(p for p in base.glob("*/*") if p.is_dir()):
            try:
                pack = json.loads((d / "pack.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            skill = pack["skill"]
            orders, view, usd = [], "", 0.0
            steps, files = _stage_files(d, V.gz)
            for name in ("fast", "slow", "slow06", "slow_partial", "slow03", "slow03.recovered", "slow04"):
                jf = d / f"{name}.json"
                if not jf.exists():
                    continue
                try:
                    doc = json.loads(jf.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                decision = doc.get("decision") or {}
                debate = doc.get("debate") or {}
                cands = doc.get("candidates") or {}
                usd += doc.get("cost_usd") or 0
                if decision:
                    view = str(decision.get("stance") or decision.get("action") or view)[:400]
                elif debate:
                    view = str(debate.get("verdict") or debate.get("skill_fit") or view)[:400]
                elif cands:
                    main = cands.get("main") or {}
                    view = str(main.get("direction") or main.get("code") or view)[:400]
                for o in (((doc.get("case") or {}).get("action") or {}).get("orders") or decision.get("orders") or []):
                    if o.get("price") and o.get("side") in ("BUY", "SELL"):
                        orders.append({"t": o.get("t") or pack["at"][11:19], "code": o.get("code") or pack["code"], "name": pack.get("name"),
                                       "side": o["side"], "px": o["price"], "qty": o.get("qty") or 0, "op": o.get("op") or "限价",
                                       "why": o.get("why") or decision.get("action", "")})
            ok_steps = {s["name"] for s in steps if s.get("ok")}
            for sf in (d / "slow" / "session.json", d / "fast" / "session.json", d / "base" / "session.json"):
                if not sf.exists():
                    continue
                try:
                    ses = json.loads(sf.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                for t in ses.get("turns") or []:
                    if t.get("ok"):
                        continue
                    sig = str(t.get("sig") or "")
                    # 已有成功/重解析版本时，不再重复展示同一阶段的旧失败
                    if any(sig == n or sig.startswith(n + "-") for n in ok_steps):
                        continue
                    steps.append({"name": f"会话:{sig}", "ok": False, "usd": t.get("usd") or 0, "secs": None,
                                  "err": ";".join(t.get("errors") or [])[:200]})
            if not steps:
                continue
            same = next((b for b in data.get("books") or [] if b.get("skill") == skill), None)
            ok = any((d / f"{x}.json").exists() for x in ("slow", "fast", "slow06", "slow03.recovered"))
            versions = [{"dir": d.name, "trig": pack["at"][11:19], "start": pack["at"], "why": pack["question"], "boot": False,
                         "total": 0, "result": "ok" if ok else "failed/原始", "usd": round(usd, 4), "k3": 0,
                         "steps": steps, "files": files, "orders": orders, "view": view, "stop": False, "sizes": {}}]
            disp = (f"{pack['name']}({pack['code']})" if pack.get("name") else str(pack.get("code") or "")) if pack.get("code") else ""
            out.append({"id": f"consult_{skill}_{d.name}", "name": f"按需咨询·{skill}" + (f" · {disp}" if disp else ""), "mode": "consult", "kind": "candidate", "skill": skill,
                        "audit": [], "nav0": None, "nav1": None, "ret": None, "trades": [], "suggestions": orders, "positions": {}, "events": [],
                        "keep": [], "versions": versions, "mentor_day": (same or {}).get("mentor_day"), "codes": [pack["code"]]})
    out += planned_book(data, day)
    return out


def planned_book(data, day):
    """今天预设对话的触发记录(含失败原因)进同一导航；没有触发就不出这本。"""
    sf = ROOT / "results" / "_live" / "planned_state.json"
    cf = ROOT / "scripts" / "services" / "liveline" / "runtime" / "planned_dialogues.json"
    if not sf.exists():
        return []
    try:
        attempts = json.loads(sf.read_text(encoding="utf-8")).get("attempts") or {}
        tasks = {t["id"]: t for t in json.loads(cf.read_text(encoding="utf-8")).get("tasks") or []} if cf.exists() else {}
    except ValueError:
        return []
    sys.path.insert(0, str(ROOT / "scripts" / "paperline"))
    import viewer as V
    versions = []
    for key, a in sorted(attempts.items()):
        if not key.startswith(day + ":"):
            continue
        tid = key.split(":", 1)[1]
        task = tasks.get(tid, {})
        status, err = a.get("status"), a.get("error") or ""
        skill, code, question = task.get("skill") or "", task.get("code") or "", task.get("question") or tid
        d = ROOT / "results" / "_live" / day / "consult" / skill / _consult_id(day, skill, code, question) if skill else None
        steps, files, orders, view = [], {}, [], err[:400] or status
        if d is not None and d.exists():
            steps, files = _stage_files(d, V.gz)
            for name in ("fast", "slow06", "slow", "slow_partial", "slow03", "slow03.recovered", "slow04"):
                jf = d / f"{name}.json"
                if not jf.exists():
                    continue
                try:
                    doc = json.loads(jf.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                dec = doc.get("decision") or {}
                deb = doc.get("debate") or {}
                cds = doc.get("candidates") or {}
                if dec:
                    view = str(dec.get("stance") or dec.get("action") or view)[:400]
                elif deb:
                    view = str(deb.get("verdict") or deb.get("skill_fit") or view)[:400]
                elif cds:
                    main = cds.get("main") or {}
                    view = str(main.get("direction") or main.get("code") or view)[:400]
                orders += [o for o in (dec.get("orders") or ((doc.get("case") or {}).get("action") or {}).get("orders") or [])
                           if o.get("price") and o.get("side") in ("BUY", "SELL")]
        if not steps:
            steps = [{"name": "planned", "ok": status == "ok", "usd": 0, "secs": None, "err": err[:200]}]
        codes = [code] if code and code != "AUTO" else []
        codes += [c for c in task.get("compare_codes") or [] if c]
        versions.append({"dir": tid, "trig": str(a.get("at", ""))[11:19], "start": a.get("at"), "why": question,
                         "boot": False, "total": 0, "result": status, "usd": 0, "k3": 0,
                         "steps": steps, "files": files, "orders": orders, "view": view, "stop": False, "sizes": {},
                         "codes": codes})
    if not versions:
        return []
    return [{"id": f"v2_planned_{day}", "name": "v2预设触发(含失败)", "mode": "planned", "kind": "candidate", "skill": "",
             "audit": [], "nav0": None, "nav1": None, "ret": None, "trades": [], "suggestions": [], "positions": {}, "events": [],
             "keep": [], "versions": versions, "mentor_day": None, "codes": [t.get("code") for t in tasks.values() if t.get("code") and t.get("code") != "AUTO"]}]


def mentor_day_returns(day):
    """导师真人当日收益率（nav_day 当日 vs 前一交易日）；取不到返回空。"""
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "services" / "document" / "bilibili_backfill"))
        import manual_backfill as mb
        c = mb.db().cursor()
        c.execute("select ledger, record_time, json_unquote(json_extract(payload_json,'$.index')) from tzzb_record "
                  "where record_type='nav_day' and is_deleted=0 and record_time <= %s order by record_time", (day + " 23:59:59",))
        pts = {}
        for led, t, v in c.fetchall():
            if v in (None, "null"):
                continue
            pts.setdefault(led, {})[str(t)[:10]] = float(v)
        out = {}
        for led, d in pts.items():
            ks = sorted(d)
            if len(ks) >= 2 and ks[-1] == day:
                out[led] = round((d[ks[-1]] / d[ks[-2]] - 1) * 100, 2)
        return out
    except Exception:   # noqa: BLE001
        return {}


def extra_books(data, day=None):
    """左侧独立入口：你的实盘腿 + 每名导师真人腿；不依赖当天有没有 v2 咨询书。
    这些书 versions 为空，只用于在分时图上画 BS 点。"""
    out = []
    user = data.get("user") or []
    ucodes = sorted({str(x[1]) for x in user if x and len(x) > 1})
    if ucodes:
        out.append({"id": "USER_REAL", "name": "你的实盘腿（仅成交）", "mode": "real", "kind": "user", "skill": "",
                    "audit": [], "nav0": None, "nav1": None, "ret": None, "trades": [], "suggestions": [],
                    "positions": {}, "events": [], "keep": [], "versions": [], "mentor_day": None, "codes": ucodes})
    try:
        ledgers = json.loads((ROOT / "scripts" / "services" / "mentor" / "tzzb" / "tzzb_ledgers.json").read_text(encoding="utf-8"))
        names = {x.get("ledger"): x.get("name") or x.get("ledger") for x in ledgers if x.get("ledger")}
    except (OSError, ValueError):
        names = {}
    day_ret = mentor_day_returns(day) if day else {}
    for led, rows in (data.get("mentor") or {}).items():
        codes = sorted({str(x[1]) for x in rows if x and len(x) > 1})
        if not codes:
            continue
        st = (data.get("mentor_stats") or {}).get(led) or {}
        ret1 = day_ret.get(led)
        tag = ""
        if st.get("ret20") is not None and st.get("avg") is not None:
            tag = f"(近20日{st['ret20']:+.1f}%·日均{st['avg']:+.2f}%" + (f"·今{ret1:+.2f}%" if ret1 is not None else "") + ")"
        elif ret1 is not None:
            tag = f"(今{ret1:+.2f}%)"
        pin = "★ " if led in (data.get("mentor_pinned") or []) else ""
        out.append({"id": f"MENTOR_{led}", "name": f"{pin}导师真人·{names.get(led, led)}{tag}", "mode": "real", "kind": "mentor", "skill": led,
                    "audit": [], "nav0": None, "nav1": None, "ret": ret1, "trades": [], "suggestions": [],
                    "positions": {}, "events": [], "keep": [], "versions": [], "mentor_day": None, "codes": codes})
    return out


def inject(data, all_days=None):
    html = TPL.read_text(encoding="utf-8")
    html = html.replace("/*__DATA__*/", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"), 1)
    html = html.replace("const DATA = JSON.parse", "let DATA = JSON.parse", 1)
    html = html.replace('<div class="wrap">', '<div class="card"><label>日期 <select id="daySelect"></select></label></div><div class="wrap">', 1)
    html = html.replace("function renderSummary(){", """function knowledgeCard(){
  const K=DATA.knowledge||{}, rows=Object.entries(K).map(([code,p])=>{
    const m=p.context.market||{}, t=p.context.theme||{}, f=p.forecast||{};
    return `<tr><td>${nmTag(code)}</td><td>${esc(m.cycle||'未标')}</td><td>${esc((t.zibei||[]).map(z=>z.py+':'+z.n).join(' / '))}</td><td>${p.cases.length}</td><td>${esc(f.n??'-')}</td></tr>`;
  }).join('');
  return `<div class="card"><h2>公共情境与跨skill证据（知识底座 v1）</h2>${rows ? `<table><tr><th>代码 / 股票</th><th>市场周期</th><th>字辈</th><th>案例</th><th>预测样本</th></tr>${rows}</table>` : '该日期之前没有可用情境快照，不伪造。'}</div>`;
}
function renderSummary(){""", 1)
    html = html.replace("  ${multiCard()}", "  ${multiCard()}${knowledgeCard()}", 1)
    day_data = {k: v for k, v in (all_days or {data["date"]: data}).items() if k != data["date"]}
    html = html.replace("renderNav(); renderSummary();", """const DAY_DATA = __DAY_DATA__;
DAY_DATA[DATA.date] = DATA;
const daySelect = document.getElementById('daySelect');
daySelect.innerHTML = Object.keys(DAY_DATA).sort().map(x=>`<option value="${x}">${x}</option>`).join('');
daySelect.innerHTML = Object.keys(DAY_DATA).sort().map(x=>`<option value="${x}">${x}</option>`).join('');
const LATEST_DAY = Object.keys(DAY_DATA).sort().at(-1);
if (LATEST_DAY) { DATA = DAY_DATA[LATEST_DAY]; CUR = null; SHOW_USER = DATA.user.length > 0; document.getElementById('d').textContent = DATA.date; }
daySelect.value = DATA.date;
daySelect.onchange = e => { DATA = DAY_DATA[e.target.value]; CUR = null; SHOW_USER = DATA.user.length > 0; document.getElementById('d').textContent = DATA.date; renderNav(); renderSummary(); };
renderNav(); renderSummary();""".replace("__DAY_DATA__", json.dumps(day_data, ensure_ascii=False).replace("</", "<\\/")), 1)
    return html


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2026-10-30")
    ap.add_argument("--dates", help="逗号分隔多个日期；单 HTML 内切换，默认只用 --date")
    ap.add_argument("--out", default=str(ROOT / "docs" / "private" / "replay_viewer.html"))
    ap.add_argument("--allow-public", action="store_true", help="显式允许把含实盘成交的 viewer 写到非 private/results 路径")
    a = ap.parse_args()
    if a.dates:
        days = sorted(set(x.strip() for x in a.dates.split(",") if x.strip()))
    else:
        # 默认最新一天，但历史日期保留可查询(11/2 用户令)：带最近 5 个有数据的日期
        found = {p.name[len("viewer_"):-len(".html")] for p in (ROOT / "results" / "inv-stock" / "paperline").glob("viewer_*.html")}
        found |= {p.name for p in (ROOT / "results" / "_live").glob("20*") if p.is_dir()}
        # 11/3 修: 只要真实、且不晚于当前查看日的日期；排除测试/未来目录(11-04、2099-01-02)
        valid = []
        for x in set(found) | {a.date}:
            try:
                if x <= a.date and dt.date.fromisoformat(x).year <= dt.date.today().year + 1:
                    valid.append(x)
            except ValueError:
                continue
        days = sorted(valid)[-5:]
    sys.path.insert(0, str(ROOT / "scripts" / "paperline"))
    import viewer
    store = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
    all_days = {}
    try:
        for day in days:
            argv = sys.argv
            try:
                sys.argv = [str(ROOT / "scripts" / "paperline" / "viewer.py"), "--date", day]
                viewer.main()  # 先让原 viewer 产出同一份 dark mode + BS 图数据，再注入公共情境
            finally:
                sys.argv = argv
            original = ROOT / "results" / "inv-stock" / "paperline" / f"viewer_{day}.html"
            text = original.read_text(encoding="utf-8")
            m = re.search(r'<script id="data" type="application/json">([\s\S]*?)</script>', text)
            if not m:
                raise ValueError(f"原 viewer 缺 DATA: {original}")
            data = json.loads(m.group(1))
            data["knowledge"] = knowledge_for(store, day)
            # 左侧导师真人(11/3 用户令): 当天有真实买卖腿的 tzzb skill 全部显示；
            # 你选的(selected_mentors.active)置顶，其余按近20日收益率 ASC(低→高，空值最后)。
            sel = mentor_selection(day)
            ranked = {x["id"]: x for x in (sel or {}).get("ranked") or [] if x.get("id")}
            try:
                ledgers = json.loads((ROOT / "scripts" / "services" / "mentor" / "tzzb" / "tzzb_ledgers.json").read_text(encoding="utf-8"))
                all_skills = {x.get("ledger") for x in ledgers if x.get("ledger")}
            except (OSError, ValueError):
                all_skills = set(ranked)
            allm = viewer.mentor_trades(day, all_skills)
            if allm:
                selected = [x for x in ((sel or {}).get("active") or (sel or {}).get("premarket") or []) if x in allm and x in all_skills]
                others = [x for x in allm if x not in selected]
                others.sort(key=lambda x: (ranked.get(x, {}).get("ret20") is None, ranked.get(x, {}).get("ret20") or 0))
                order = selected + others
                data["mentor"] = {x: allm[x] for x in order}
                data["mentor_stats"] = {x: ranked[x] for x in order if x in ranked}
                data["mentor_pinned"] = selected
            # 左侧独立入口：你的实盘腿 + 每名导师真人腿（不依赖当天有没有 v2 咨询书）
            data["books"] = list(data.get("books") or []) + consult_books(data, day) + extra_books(data, day)
            extra = {c for b in data["books"] for c in (b.get("codes") or []) if c}
            extra |= {str(x[1]) for v in (data.get("mentor") or {}).values() for x in v if len(x) > 1}
            extra |= {str(x[1]) for x in (data.get("user") or []) if len(x) > 1}
            # 11/6 用户令: 页面凡出现代码处都要带股票名。咨询/计划书/持仓的代码晚于原 viewer 生成，
            # 原 data["names"] 只覆盖 live_* 账本，这里按当天 security_master 补齐(只读，零 token)。
            shown = set(extra)
            for b in data["books"]:
                shown |= {c for c in (b.get("codes") or []) if c}
                shown |= {t.get("code") for t in (b.get("trades") or []) if t.get("code")}
                shown |= {t.get("code") for t in (b.get("suggestions") or []) if t.get("code")}
                shown |= set(b.get("positions") or {})
                for v in b.get("versions") or []:
                    shown |= {c for c in (v.get("codes") or []) if c}
                    shown |= {o.get("code") for o in (v.get("orders") or []) if o.get("code")}
            known = data.get("names") or {}
            missing_names = {c for c in shown if c and c not in known}
            if missing_names:
                data["names"] = {**known, **viewer.names_of(day, missing_names)}
            missing = extra - set(data.get("charts") or {})
            if missing:   # 用户/导师 BS 点对应的分钟图补齐
                data.setdefault("charts", {}).update(viewer.charts(day, missing))
            all_days[day] = data
    finally:
        store.close()
    current = all_days[a.date]
    # 隐私闸(11/3): 含用户成交的 viewer 只许写 docs/private/ 或 results/；两者都已 gitignore
    parts = {p.lower() for p in Path(a.out).resolve().parts}
    if current.get("user") and not ({"private", "results"} & parts) and not a.allow_public:
        raise SystemExit(f"拒绝写入公开路径: {a.out} (含实盘成交; 改到 docs/private/ 或 results/，或显式加 --allow-public)")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # 11/29: 原子写；tzzb 自动重建与 check_md 重建并发时，读者不会读到半个 HTML
    tmp = out.with_name(out.name + f".tmp{os.getpid()}")
    tmp.write_text(inject(current, all_days), encoding="utf-8")
    os.replace(tmp, out)
    print(f"→ {a.out} (继承原 viewer dark mode / 左侧菜单 / BS 画法；{len(all_days)} 天可切换；{len(current['knowledge'])} 个公共情境)")


if __name__ == "__main__":
    main()
