# -*- coding: utf-8 -*-
"""持久化预设对话：空预设不跑；按时间唤醒，成功/失败均留痕，CLI重启不丢。"""
import argparse
import datetime as dt
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts" / "ontology" / "knowledge"), str(ROOT / "scripts" / "services" / "liveline" / "runtime"), str(ROOT / "scripts" / "utils" / "hermes")]
from store import KnowledgeStore  # noqa: E402
from mentor_consult import build_pack, consult_id  # noqa: E402   # 11/5 用户: 不再分 fast/slow; 只跑 full_slow
from full_chain import full_slow  # noqa: E402
from linkage import build as build_linkage  # noqa: E402
from freshness import live02  # noqa: E402
from context_pack import get_context_pack, ContextPending  # noqa: E402

CONFIG = json.loads((Path(__file__).parent / "planned_dialogues.json").read_text(encoding="utf-8"))
STATE = ROOT / "results" / "_live" / "planned_state.json"


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"attempts": {}}


def save_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def compare_pack(store, code, day, at):
    """11/5 修: 对比票没当日情境时补建最近完成日；仍失败就给空情境，不能拖垮主任务。
    原实现直接 get_context_pack，任何一只对比票缺快照 → ContextPending → 整条预设 fast=pending/slow=failed。"""
    try:
        return get_context_pack(store, code, f"{day}T{at}", purpose="chain04", budget="small")
    except ContextPending:
        try:
            from adapters import MarketAdapter
            prev = next((d.name for d in sorted((ROOT / "downloads" / "market").glob("20*"), reverse=True)
                         if d.name < day and (d / "kline_day.jsonl").exists()), None)
            if prev:
                MarketAdapter(store).ingest_day(prev, "", [code])
                k = get_context_pack(store, code, f"{day}T{at}", purpose="chain04", budget="small")
                k.setdefault("missing", []).append(f"情境用最近完成日 {prev}，非当日盘中")
                return k
        except Exception:   # noqa: BLE001
            pass
        return {"missing": [f"对比票 {code} 无当日情境（补建失败），只按实时/联动参考"], "context": {}}


def builder_for(store, task, day, at):
    def build(_store, skill, code, question, _day, _at):
        if task["code"] == "AUTO":
            from market_pack import build as build_market
            return build_market(_store, skill, question, _day, _at)
        pack = build_pack(_store, skill, code, question, _day, _at)
        comparisons = []
        for c in task.get("compare_codes") or []:
            comparisons.append({"code": c, "knowledge": compare_pack(_store, c, _day, _at),
                                "linkage": build_linkage(c, _day), "live02": live02(c, _day, _at)})
        pack["comparisons"] = comparisons
        return pack
    return build


def push_result(task, result, stage):
    import wx_send
    d = result.get("decision") or {}
    text = (f"预设 {task['id']} {stage}\n{task['skill']} {task['code']}\n"
            f"方向:{d.get('stance', result.get('status'))}\n操作:{d.get('action', '')}\n"
            f"置信:{(d.get('confidence') or {}).get('raw', '候选')}\n失效:{d.get('invalid_if', '')}\n下一查:{d.get('next_check', '')}")
    gate = d.get("order_gate") or {}
    if gate.get("rejected"):
        fixes = []
        for r in gate["rejected"]:
            q = (r.get("order") or {}).get("qty")
            fx, unit = r.get("qty_fix"), r.get("unit") or ""
            fixes.append(f"{q}→{fx}{unit}" if fx is not None else f"{q}✗")
        text += "\n数量闸(G2): " + " / ".join(fixes)
    return wx_send.send(text, src=f"planned_{task['id']}", raw=True, wait=120)


def run_task(store, task, day, at, execute):
    if not execute:
        return {"id": task["id"], "executed": False, "status": "planned"}
    out = ROOT / "results" / "_live" / day / "consult"
    builder = builder_for(store, task, day, at)
    # 11/5 用户令: 不再区分 fast/slow, 统一只跑 02→03→04→06(完整版)
    try:
        slow = full_slow(store, task["skill"], task["code"], task["question"], day, at, out, pack_builder=builder)
    except Exception as e:   # noqa: BLE001
        slow = {"executed": False, "status": "failed", "error": f"{type(e).__name__}: {e}"}
    if task.get("push"):
        push_result(task, slow, "slow_full")
    return {"id": task["id"], "executed": True, "slow": slow}


def reconcile(day):
    """把被 CLI 重启/进程被杀留下的 started 按磁盘 slow.json 回填为 ok/failed。
    11/6 bug: 09:33 芷影的 slow.json 已写 ok，但进程在状态回写前被杀，state 停在 started，
    UI 便显示 0.0 秒 / NaNKB / 缺文件。"""
    state = load_state()
    changed = []
    for key, v in list((state.get("attempts") or {}).items()):
        if not key.startswith(day + ":") or (v or {}).get("status") != "started":
            continue
        tid = key.split(":", 1)[1]
        task = next((t for t in CONFIG["tasks"] if t["id"] == tid), None)
        if not task:
            continue
        try:
            cid = consult_id(day, task["skill"], task["code"], task["question"])
            p = ROOT / "results" / "_live" / day / "consult" / task["skill"] / cid / "slow.json"
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            continue
        s = d.get("status")
        if s == "ok":
            v["status"] = "ok"
            v["reconciled"] = dt.datetime.now().isoformat(timespec="seconds")
            changed.append(key)
        elif s in ("failed", "partial"):
            v["status"] = s
            v["error"] = d.get("error") or ""
            changed.append(key)
    if changed:
        save_state(state)
    return changed


def run_due(now, execute=False):
    day, at = now.date().isoformat(), now.strftime("%H:%M:%S")
    if execute:
        # 11/7 P0：预设任务每分钟跑一次 = 天然的 runtime 心跳；分钟线/线程盯盘掉线在这里重拉。
        try:
            from runtime import ensure as runtime_ensure
            runtime_ensure(day, at[:5])
        except Exception as e:   # noqa: BLE001
            print(f"[runtime] ensure skip: {type(e).__name__}: {e}", file=sys.stderr)
    reconcile(day)   # 11/6: 先回填被杀进程留下的 started（按磁盘 slow.json）
    state = load_state()
    done = []
    if at >= CONFIG["prepare"]["time"]:
        plan = ROOT / "results" / "_live" / day / "session_plan.json"
        if not plan.exists():
            plan.parent.mkdir(parents=True, exist_ok=True)
            plan.write_text(json.dumps({"date": day, "prepared_at": now.isoformat(timespec="seconds"),
                                        "mentor_sessions": {t["skill"]: str(uuid.uuid5(uuid.NAMESPACE_URL, f"{day}:{t['skill']}")) for t in CONFIG["tasks"]}}, ensure_ascii=False, indent=1), encoding="utf-8")
    for task in CONFIG["tasks"]:
        key = f"{day}:{task['id']}"
        if task.get("date") and task["date"] != day:
            continue   # 11/2 用户令：预设按日期生效，旧预设不隔日重复
        if not task.get("enabled") or at < task["time"] or key in state["attempts"]:
            continue
        state["attempts"][key] = {"at": now.isoformat(timespec="seconds"), "status": "started" if execute else "dry"}
        if execute:
            save_state(state)  # 先占住，防CLI重启/下一分钟重复烧token
        try:
            store = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
            try:
                result = run_task(store, task, day, at, execute)
            finally:
                store.close()
            # 11/5: 原来只要 run_task 返回就记 ok，fast/slow 失败也看不出来；按实际状态记
            # 11/5 用户: 不再有 fast, 缺省视为 ok, 只看 slow
            st = "ok" if execute else "dry"
            if execute and isinstance(result, dict):
                fs = ((result.get("fast") or {}).get("status") or "ok")
                ss = ((result.get("slow") or {}).get("status") or "")
                if fs != "ok" or ss != "ok":
                    st = "partial" if ss == "partial" else "failed"
                    state["attempts"][key]["error"] = f"fast={fs or '?'} slow={ss or '?'}"
            state["attempts"][key]["status"] = st
            # 11/7 决策账本：记预设的 计划/触发/决策 时间；不改变原状态机
            if execute:
                try:
                    sys.path.insert(0, str(ROOT / "scripts"))
                    from ontology import ledger as DL
                    pm = dt.datetime.fromtimestamp((Path(__file__).parent / "planned_dialogues.json").stat().st_mtime).isoformat(timespec="seconds")
                    pf = DL.put_fact(fact_id=f"plan:{day}:{task['id']}", kind="plan", subject=str(task.get("code") or ""),
                                     predicate="preset", object=task.get("question") or "", recorded_at=pm,
                                     valid_from=f"{day}T{task.get('time')}:00", source_id="planned_dialogues",
                                     evidence=json.dumps(task, ensure_ascii=False)[:1000])
                    DL.log_decision(decision_id=f"planned:{day}:{task['id']}", trace_id=f"planned:{task['id']}:{day}",
                                    planned_at=pm, scheduled_for=f"{day}T{task.get('time')}:00",
                                    triggered_at=now.isoformat(timespec="seconds"), decision_at=now.isoformat(timespec="seconds"),
                                    world_at=f"{day}T{task.get('time')}:00", skill=task.get("skill"),
                                    scope=str(task.get("code") or ""), action="preset",
                                    stance=task.get("question"), orders=[],
                                    review={"run_status": st}, inputs=[{"fact_id": pf["fact_id"], "role": "plan"}])
                except Exception as e:   # noqa: BLE001
                    print(f"[ledger] planned skip: {type(e).__name__}: {e}", file=sys.stderr)
            done.append(result)
        except Exception as e:  # 不反复回炉；错误保留，人工决定是否重跑
            state["attempts"][key].update(status="failed", error=f"{type(e).__name__}: {e}")
            done.append({"id": task["id"], "executed": False, "status": "failed", "error": str(e)})
        if execute:
            save_state(state)
    return done


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", help="测试用 YYYY-MM-DDTHH:MM:SS")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--reconcile", action="store_true", help="按磁盘 slow.json 回填 started 状态")
    a = ap.parse_args()
    if a.reconcile:
        day = (dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now()).date().isoformat()
        print(json.dumps({"reconciled": reconcile(day)}, ensure_ascii=False))
        raise SystemExit(0)
    now = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now()
    print(json.dumps(run_due(now, a.execute), ensure_ascii=False, indent=1))
