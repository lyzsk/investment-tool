# -*- coding: utf-8 -*-
"""recall.py — P2 事件触发再决策（2026-11-07 用户批）

口径（用户原话）：
  预设 chain 跑完 → 推微信结果 → 失效 → 再跑 chain → 再推微信结果 → 用户盘中追问可继续；
  每一次 chain 都带连续的 as-of 实况条件（prev_decision + since_prev + snapshot_id）。

边界：
  - 触发源 = thread_watch 的 invalid_if / next_check 命中；命中先由 thread_watch 推零 token 机械提醒。
  - 自动重跑上限：每 thread 每日 1 次（THREAD_RECALL_MAX）、全局每日 10 次（THREAD_RECALL_DAY_MAX）；
    用户手动追问不占这个上限。
  - 冻结（paperline 式）：同一 thread 已在 queued/running 时不再入队；跑完才 re-arm；
    同一 thread 自动重跑用满上限后不再自动跑。
  - 不自动交易；重判结果只推微信 + 落 thread/ledger。
  - 开关：chain_flags.txt 的 THREAD_RECALL=0 可整体关闭；默认 1。

产物：
  results/_live/<day>/threads/recall_queue.jsonl（append-only 入队）
  results/_live/<day>/threads/recall_state.json（queued/running/done/failed + 计数）
  results/_live/<day>/consult/<skill>/<cid>/（full_slow 全量落盘）
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LIVE = Path(os.environ.get("LIVE_RESULTS_ROOT", str(ROOT / "results" / "_live")))
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "scripts" / "ontology" / "knowledge"),
                str(ROOT / "scripts" / "utils" / "lib"), str(ROOT / "scripts" / "utils" / "hermes")]


def flag(name, default=""):
    if os.environ.get(name) is not None:
        return os.environ[name]
    try:
        for line in (ROOT / "scripts" / "utils" / "llm" / "chain_flags.txt").read_text(encoding="utf-8").splitlines():
            k, _, v = line.split("#")[0].partition("=")
            if k.strip() == name:
                return v.strip()
    except OSError:
        pass
    return default


def _path(day, name):
    return LIVE / day / "threads" / name


def load_state(day):
    try:
        return json.loads(_path(day, "recall_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"threads": {}, "day_count": 0, "ids": []}


def save_state(day, st):
    p = _path(day, "recall_state.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def queue(day):
    p = _path(day, "recall_queue.jsonl")
    if not p.exists():
        return []
    out = []
    for line in p.open(encoding="utf-8", errors="replace"):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def enqueue(day, entry, hits, at=None):
    """命中后入队；同一 thread 冻结/上限/全局上限都返回原因，不抛。"""
    if str(flag("THREAD_RECALL", "1")).strip() == "0":
        return {"queued": False, "reason": "off"}
    at = str(at or dt.datetime.now().strftime("%H:%M:%S"))[:8]
    tid = str(entry.get("thread_id") or f"{entry.get('skill')}:{entry.get('code')}:{day}")
    st = load_state(day)
    rec = st["threads"].setdefault(tid, {"count": 0, "status": "idle"})
    if rec.get("status") in ("queued", "running"):
        return {"queued": False, "reason": "frozen", "status": rec.get("status")}
    max_per = int(flag("THREAD_RECALL_MAX", "1") or 1)
    if int(rec.get("count") or 0) >= max_per:
        return {"queued": False, "reason": "thread_cap", "count": rec.get("count")}
    day_max = int(flag("THREAD_RECALL_DAY_MAX", "10") or 10)
    if int(st.get("day_count") or 0) >= day_max:
        return {"queued": False, "reason": "day_cap", "day_count": st.get("day_count")}
    raw = f"{tid}|{entry.get('decision_id')}|{at}"
    qid = "recall:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    if qid in set(st.get("ids") or []):
        return {"queued": False, "reason": "duplicate"}
    item = {"id": qid, "at": at, "day": day, "thread_id": tid,
            "decision_id": entry.get("decision_id"), "skill": entry.get("skill"), "code": entry.get("code"),
            "name": entry.get("name"), "world_at": entry.get("world_at"), "price": entry.get("price"),
            "stance": entry.get("stance"), "action": entry.get("action"), "invalid_if": entry.get("invalid_if"),
            "next_check": entry.get("next_check"), "orders": entry.get("orders") or [],
            "triggers": [{k: x.get(k) for k in ("kind", "rule", "现价", "均价", "阈值", "日高", "回落%", "zt", "到点")}
                         for x in (hits or [])]}
    p = _path(day, "recall_queue.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")
    rec.update(status="queued", count=int(rec.get("count") or 0) + 1, queued_at=f"{day}T{at}", last_decision_id=entry.get("decision_id"))
    st["day_count"] = int(st.get("day_count") or 0) + 1
    st.setdefault("ids", []).append(qid)
    save_state(day, st)
    return {"queued": True, "id": qid, "count": rec["count"], "day_count": st["day_count"]}


def _question(item):
    kinds = "、".join(str((x.get("rule") or {}).get("kind") or x.get("kind")) for x in item.get("triggers") or []) or "失效条件"
    return (f"上一版决策已触发失效/到点（{kinds}）。这是同一只票的连续重判：先读 pack.prev_decision 和 since_prev，"
            f"写清和上一版比实际变了什么、维持还是改判；再给当前 BS 点位（限价单或条件单）、条件、置信和失效点。"
            f"不重复上一版全文，不假装不知道上一版。")


def _push(item, result, at, dry=False):
    d = result.get("decision") or {}
    gate = d.get("order_gate") or {}
    text = (f"【失效重判】{item.get('day')} {at}\n{item.get('skill')} {item.get('name') or ''}({item.get('code')})\n"
            f"上一版 {str(item.get('world_at') or '')[11:16]}：{item.get('stance') or ''}\n"
            f"触发：{'; '.join(str((x.get('rule') or {}).get('kind') or x.get('kind')) for x in item.get('triggers') or [])}\n"
            f"重判：{d.get('stance') or result.get('status')}\n操作：{d.get('action') or ''}\n"
            f"置信：{(d.get('confidence') or {}).get('raw') if isinstance(d.get('confidence'), dict) else d.get('confidence')}\n"
            f"失效：{d.get('invalid_if') or ''}\n下一查：{d.get('next_check') or ''}")
    if gate.get("rejected"):
        text += f"\n数量/价格闸拒绝 {len(gate['rejected'])} 张(见 thread/consult 落盘)"
    text += "\n(自动重判 1 次/票/日；手动追问可继续；不自动交易)"
    if dry:
        print("DRY " + text.replace("\n", " | "))
        return True
    try:
        import wx_send
        wx_send.send(text, src="thread_recall", raw=True, wait=120)
        return True
    except Exception as e:   # noqa: BLE001
        print(f"[recall] push failed {type(e).__name__}: {e}", file=sys.stderr)
        return False


def _run_chain(item, at):
    from store import KnowledgeStore
    from full_chain import full_slow
    store = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
    try:
        return full_slow(store, item["skill"], item["code"], _question(item), item["day"], at,
                         LIVE / item["day"] / "consult")
    finally:
        store.close()


def run_pending(day, at=None, chain_fn=None, push=True, dry=False, max_items=5):
    """消费 queued 项；每次只跑一个，失败不自动回炉。测试可传 chain_fn 假链。"""
    at = str(at or dt.datetime.now().strftime("%H:%M:%S"))[:8]
    st = load_state(day)
    ran = []
    for item in queue(day):
        if len(ran) >= max_items:
            break
        tid = item.get("thread_id")
        rec = st["threads"].get(tid) or {}
        if rec.get("status") != "queued":
            continue
        rec["status"] = "running"
        rec["started_at"] = f"{day}T{at}"
        save_state(day, st)
        try:
            result = (chain_fn or _run_chain)(item, at)
            rec["status"] = "done"
            rec["finished_at"] = f"{day}T{dt.datetime.now().strftime('%H:%M:%S')}"
            rec["result_status"] = result.get("status")
            rec["new_decision_id"] = (result.get("decision") or {}).get("decision_id") if isinstance(result.get("decision"), dict) else None
            if push:
                rec["pushed"] = _push(item, result, at, dry=dry)
            ran.append({"id": item.get("id"), "thread_id": tid, "status": rec["status"], "result_status": result.get("status")})
        except Exception as e:   # noqa: BLE001
            rec["status"] = "failed"
            rec["error"] = f"{type(e).__name__}: {e}"[:300]
            rec["finished_at"] = f"{day}T{dt.datetime.now().strftime('%H:%M:%S')}"
            ran.append({"id": item.get("id"), "thread_id": tid, "status": "failed", "error": rec["error"]})
        save_state(day, st)
    return {"day": day, "at": at, "ran": ran}


def status(day):
    st = load_state(day)
    return {"day": day, "day_count": st.get("day_count"), "threads": st.get("threads"), "queue": len(queue(day))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--at", default=dt.datetime.now().strftime("%H:%M:%S"))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if a.status:
        print(json.dumps(status(a.date), ensure_ascii=False, indent=1))
        return
    if a.run:
        while dt.datetime.now().strftime("%H:%M") <= "15:05":
            try:
                r = run_pending(a.date, dt.datetime.now().strftime("%H:%M:%S"), dry=a.dry)
                if r["ran"]:
                    print(json.dumps(r, ensure_ascii=False))
            except Exception as e:   # noqa: BLE001
                print(f"[recall] {type(e).__name__}: {e}", file=sys.stderr)
            time.sleep(20)
        return
    print(json.dumps(run_pending(a.date, a.at, dry=a.dry), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
