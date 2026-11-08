# -*- coding: utf-8 -*-
"""通达信 TCP 防护自测：不连接真实服务器，只验证返回值语义与记账。"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "utils" / "lib"))
import req_guard as RG  # noqa: E402
import tdx_guard as TG  # noqa: E402


def main():
    with tempfile.TemporaryDirectory() as tmp:
        RG.GUARD_DIR = Path(tmp)
        RG._CACHE.clear()
        assert TG.call("fake", 1, lambda: [{"p": 1}]) == [{"p": 1}]
        assert TG.call("fake", 1, lambda: None) is None
        assert TG.call("fake", 1, lambda: []) == []
        c = json.loads((Path(tmp) / f"tdx_requests_{__import__('datetime').date.today().isoformat()}.json").read_text(encoding="utf-8"))
        assert c["n"] == 3 and c["ok"] == 1
        assert c["fail"]["UNAVAILABLE"] == 1 and c["fail"]["NO_DATA"] == 1
        print("tdx_guard selftest: ALL PASS")


if __name__ == "__main__":
    main()
