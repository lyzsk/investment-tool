# -*- coding: utf-8 -*-
"""UP 画面 BS 分型与 as-of 情境自测（零 token，只读历史行情）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "services" / "mentor" / "internal")]
import up_situation_build as US  # noqa: E402


def check(name, cond, detail=""):
    print(("OK  " if cond else "FAIL") + f" {name}" + (f" | {detail}" if detail else ""))
    assert cond, f"{name}: {detail}"


def main():
    days = US.trade_days()
    # A级：文字里明确交易分钟
    r = US.locate("2026-11-06", "002708", 19.65, "B点在19.65，09:44", days)
    check("explicit time -> A", r[1] == "2026-11-06T09:44:00" and r[2] == "explicit_minute" and r[3] == "A", str(r))
    # B级：20.69 在 11/06 只被 10:36 那一根分钟的高低覆盖，可定位
    r = US.locate("2026-11-06", "002708", 20.69, "B点在20.69附近", days)
    check("unique minute -> B", r[1] == "2026-11-06T10:36:00" and r[2] == "inferred_minute" and r[3] == "B", str(r))
    sit = US.situation_for("2026-11-06", r[1], "002708", 20.69)
    check("B gets as-of situation", sit["as_of"] == r[1] and sit["quality"] == "full", str(sit["quality"]))
    check("situation has full market", len((sit.get("market_context") or {}).get("a_share") or {}) >= 5
          and bool((sit.get("market_context") or {}).get("asia")), str(sit["market_context"].keys()))
    check("outcome not in situation", "outcome" not in sit)
    # C级：19.65 出现在很多分钟，不能猜；999 对不上日线
    r = US.locate("2026-11-06", "002708", 19.65, "B点在19.65附近", days)
    check("ambiguous minute -> C unknown", r[1] is None and r[2] == "unknown" and r[3] == "C", str(r))
    r = US.locate("2026-11-06", "002708", 999.0, "B点在999附近", days)
    check("price mismatch -> C", r[1] is None and r[4] == "mismatch", str(r))
    check("video t is not trade time", US.explicit_time("B点在-位置") is None)
    marks = US.parse_marks("S点在早盘约09:50冲高段, 价位约5.05; B点在午后约13:35下跌途中, 价位约4.86")
    check("multiple B/S keep own time", len(marks) == 2 and US.explicit_time(marks[0]["time_text"]) == "09:50:00"
          and US.explicit_time(marks[1]["time_text"]) == "13:35:00", str([(m["side"], m["price"]) for m in marks]))
    rng = US.parse_marks("B点在开盘后不久(约9:40-9:50)分时低位约107.7-108附近")[0]
    check("time range is not exact", US.explicit_time(rng["time_text"]) is None and rng["price_is_range"], str(rng))
    print("\nUP situation selftest: ALL PASS")


if __name__ == "__main__":
    main()
