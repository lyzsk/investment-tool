# -*- coding: utf-8 -*-
"""api/cli.py — 工具入口（11/7 架构层；模型/agent 只读 tools.yaml）

用法:
  python scripts/api/cli.py list [--json]
  python scripts/api/cli.py call <tool> '<json params>'
  python scripts/api/cli.py call market.compute '{"feature":"regime"}'
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import yaml  # noqa: E402
from services import registry  # noqa: E402

TOOLS_FILE = ROOT / "scripts" / "api" / "tools.yaml"


def load_tools():
    doc = yaml.safe_load(TOOLS_FILE.read_text(encoding="utf-8")) or {}
    return {t["name"]: t for t in doc.get("tools") or []}


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd = sys.argv[1]
    tools = load_tools()
    if cmd in ("list", "ls"):
        out = [{"name": n, "description": t.get("description"), "input": t.get("input"),
                "as_of": t.get("as_of")} for n, t in tools.items()]
        if "--json" in sys.argv or len(sys.argv) == 2:
            print(json.dumps(out, ensure_ascii=False, indent=1))
        else:
            for x in out:
                print(f"{x['name']:28} {x['description']}")
        return 0
    if cmd != "call" or len(sys.argv) < 3:
        print(__doc__)
        return 2
    name = sys.argv[2]
    if name not in tools:
        print(json.dumps({"ok": False, "error": f"未知工具 {name}", "tools": sorted(tools)}, ensure_ascii=False))
        return 2
    params = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    try:
        result = registry.get(tools[name]["service"])(**params)
    except Exception as e:   # noqa: BLE001
        result = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    if not isinstance(result, dict):
        result = {"ok": True, "data": result}
    result.setdefault("tool", name)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
