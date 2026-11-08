# -*- coding: utf-8 -*-
"""theme_tree.py — 产业树(方向→大簇→子簇→成员) v1（2026-11-05 用户定层级）

源（权重 4 : 2.5 : 2.5 : 0.5 = 近期涨停 : rules.md 基础地图 : 统计 : 更早）：
  - md/rules.md（桃哥 1~2 年前的基础地图：## 大簇 / ### 子簇 / 成员表，名称或代码两种表头）
  - 当日涨停分析（md/<季>/<日>.md 的 ## 涨停分析；source=recent_zt, weight=4，最高）
输出：
  - downloads/ontology/theme_tree.json
  - ontology.db 的 knowledge_link（direction / cluster / sub / member 边）
API：
  canonical(name) / direction_of(name) / aliases(name)
  of(code[, day]) → {code, direction, cluster, sub, source}
  members(cluster[, sub]) / subclusters(cluster) / clusters([direction]) / directions()
  card(cluster) / cluster_pairs()   # cluster_pairs 供 topology 复用旧格式 {code: [(大簇, 子簇, 组)]}
用法：
  python scripts/ontology/knowledge/theme_tree.py --build [--date D]
  python scripts/ontology/knowledge/theme_tree.py --test
  python scripts/ontology/knowledge/theme_tree.py --show 002074
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RULES = ROOT / "md" / "rules.md"
OUT = ROOT / "downloads" / "ontology" / "theme_tree.json"
MKT = ROOT / "downloads" / "market"

WEIGHTS = {"zt_recent": 4, "rules": 2.5, "stat": 2.5, "old": 0.5}

# 大簇 → 方向
CLUSTER_DIRECTION = {
    "半导体": "科技", "AI硬件": "科技", "消费电子": "科技", "软件": "科技", "文化传媒": "科技",
    "算力工程": "科技", "通信": "科技", "数据要素": "科技", "游戏": "科技",
    "固态电池": "新能源", "光伏": "新能源", "风电": "新能源", "锂电": "新能源", "储能": "新能源",
    "智能电网": "新能源", "电力设备": "新能源", "可控核聚变": "新能源", "核电": "新能源",
    "氢能": "新能源", "新能源车": "新能源",
    "商业百货": "消费", "食品饮料": "消费", "白酒": "消费", "家电": "消费", "旅游": "消费",
    "农业": "消费", "纺织服装": "消费", "免税": "消费", "冰雪": "消费", "美容护理": "消费", "教育": "消费",
    "医药": "医药", "创新药": "医药", "CXO": "医药", "医疗器械": "医药", "医疗服务": "医药",
    "中药": "医药", "疫苗": "医药",
    "黄金": "周期", "有色": "周期", "化工": "周期", "钢铁": "周期", "煤炭": "周期", "石油": "周期",
    "建材": "周期", "航运": "周期", "电力": "周期", "小金属稀土": "周期", "工业金属": "周期", "贵金属": "周期",
    "地产": "周期", "基建": "周期",
    "机器人": "制造", "机械": "制造", "汽车": "制造", "军工": "制造", "商业航天": "制造",
    "低空经济": "制造", "电网设备": "制造", "通用设备": "制造", "专用设备": "制造",
}

# 大簇别名（第一个是 canonical 名）
ALIASES = {
    "半导体": ["半导体", "芯片产业链", "芯片", "集成电路", "芯片概念", "芯片设计", "封装测试",
               "磷化铟", "光芯片", "碳化硅", "氮化镓", "IGBT", "功率半导体", "第三代半导体", "HBM", "存储芯片"],
    "AI硬件": ["AI硬件", "AI 硬件", "算力", "算力工程", "算力概念", "光通信", "光模块", "CPO",
               "PCB", "液冷", "服务器", "数据中心", "IDC", "铜缆", "服务器电源"],
    "机器人": ["机器人", "机器人概念", "人形机器人", "减速器", "丝杠"],
    "文化传媒": ["文化传媒", "传媒", "影视", "短剧", "AI漫剧", "出版", "游戏", "IP经济"],
    "消费电子": ["消费电子", "端侧AI", "端侧 AI", "AI眼镜", "AI手机", "AI玩具", "可穿戴", "果链"],
    "软件": ["软件", "AI应用", "信创", "国产软件", "SaaS", "云计算"],
    "数据要素": ["数据要素", "数据确权", "数字经济"],
    "通信": ["通信", "5G", "6G", "通信设备"],
    "固态电池": ["固态电池", "固态电解质", "硫化锂", "固态正极", "固态负极", "固态设备", "铜箔膜"],
    "光伏": ["光伏", "光伏设备", "光伏概念", "HJT", "TOPCon", "钙钛矿", "硅料", "组件"],
    "风电": ["风电", "海上风电", "风能"],
    "锂电": ["锂电", "锂电池", "碳酸锂", "锂矿"],
    "储能": ["储能", "储能电池", "工商业储能"],
    "智能电网": ["智能电网", "电网设备", "特高压", "虚拟电厂", "电力设备"],
    "可控核聚变": ["可控核聚变", "核聚变", "聚变"],
    "核电": ["核电", "核能"],
    "氢能": ["氢能", "氢能源", "燃料电池"],
    "新能源车": ["新能源车", "新能源汽车", "汽车整车"],
    "商业百货": ["商业百货", "商业零售", "零售", "百货", "一般零售", "免税", "商超"],
    "食品饮料": ["食品饮料", "食品", "饮料", "白酒", "啤酒", "调味品", "乳业"],
    "家电": ["家电", "白色家电", "小家电"],
    "旅游": ["旅游", "旅游酒店", "酒店餐饮", "景区", "酒店", "餐饮"],
    "农业": ["农业", "种植业", "养殖业", "猪肉", "种业", "禽链", "饲料"],
    "纺织服装": ["纺织服装", "纺织", "服装"],
    "冰雪": ["冰雪", "冰雪产业", "冰雪经济", "冰雪旅游"],
    "美容护理": ["美容护理", "医美", "化妆品"],
    "教育": ["教育", "职业教育", "K12"],
    "医药": ["医药", "医药生物", "生物医药", "化学制药"],
    "创新药": ["创新药", "创新药概念", "减肥药", "ADC"],
    "CXO": ["CXO", "CRO", "CDMO"],
    "医疗器械": ["医疗器械", "医疗设备"],
    "医疗服务": ["医疗服务", "医院", "眼科"],
    "中药": ["中药", "中医药", "中药概念"],
    "疫苗": ["疫苗", "生物制品"],
    "黄金": ["黄金", "黄金概念", "贵金属", "金价"],
    "有色": ["有色", "有色金属", "工业金属", "铜", "铝", "锌"],
    "小金属稀土": ["小金属 稀土", "小金属稀土", "小金属", "稀土", "永磁", "锑", "锗", "钨", "钼"],
    "化工": ["化工", "化学制品", "化学原料", "氟化工", "磷化工", "钛白粉"],
    "钢铁": ["钢铁", "特钢", "普钢"],
    "煤炭": ["煤炭", "焦煤", "动力煤"],
    "石油": ["石油", "油气", "原油", "油服"],
    "建材": ["建材", "建筑材料", "装修建材", "水泥", "玻璃", "防水"],
    "航运": ["航运", "港口", "物流", "造船"],
    "电力": ["电力", "火电", "水电", "绿电"],
    "地产": ["地产", "房地产", "房地产开发"],
    "基建": ["基建", "一带一路", "工程建设", "专业工程"],
    "机械": ["机械", "工程机械", "通用设备", "专用设备", "机床"],
    "汽车": ["汽车", "汽车零部件", "智能驾驶", "无人驾驶", "车路云"],
    "军工": ["军工", "国防军工", "大飞机", "军贸"],
    "商业航天": ["商业航天", "航天", "卫星互联网", "卫星", "火箭"],
    "低空经济": ["低空经济", "eVTOL", "无人机", "飞行汽车"],
    "电网设备": ["电网设备", "变压器", "开关"],
}

# rules.md 里不是产业章节的 ##
SKIP_SECTIONS = {"分时盯盘", "祖训", "指标规则", "grok3"}
# 涨停分析里不是题材的 ##/### 小节
SKIP_TOPICS = {"其他", "ST股", "ST 股", "公告", "业绩"}

_ALIAS_2_CANON = {alias: canon for canon, vs in ALIASES.items() for alias in vs}
_DATA = None
_INDEX = None   # code → [(cluster, sub)]；recent 单独存


def _norm(name):
    return re.sub(r"\s+", "", str(name or ""))


def canonical(name):
    """大簇/题材名 → 标准大簇名；不认识的原样返回（去空格）。"""
    n = _norm(name)
    return _ALIAS_2_CANON.get(n, n)


def direction_of(name):
    c = canonical(name)
    if c in CLUSTER_DIRECTION:
        return CLUSTER_DIRECTION[c]
    # 子簇名（如 固态电池>正极）也能落到方向
    if ">" in str(name):
        return direction_of(str(name).split(">", 1)[0])
    return "未分类"


def aliases(name):
    c = canonical(name)
    return ALIASES.get(c, [])


def _name_map():
    """最新证券主表：{去空格名称: 代码}"""
    m = {}
    for f in sorted(MKT.glob("20*/security_master.jsonl"))[-1:]:
        for line in f.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            nm, code = _norm(r.get("name")), str(r.get("code") or "")
            if nm and code:
                m[nm] = code
    return m


_HEADER_WORDS = ("个股名称", "个股代码", "股票代码", "股票名称", "业务", "涨停数")


def parse_rules(name_map):
    """md/rules.md → [{cluster, direction, aliases, subs:[{sub, members:[...]}]}]"""
    tree, cur, sub = [], None, None
    for raw in RULES.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.rstrip()
        if line.startswith("## ") and not line.startswith("### "):
            title = line[3:].strip()
            cur = sub = None
            if title in SKIP_SECTIONS or re.match(r"^\d+\.", title):
                continue
            cl = canonical(title)
            cur = {"cluster": cl, "direction": direction_of(cl),
                   "aliases": aliases(cl), "subs": []}
            tree.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("### "):
            sub = {"sub": _norm(line[4:]), "members": []}
            cur["subs"].append(sub)
            continue
        if not line.startswith("|") or sub is None:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not any(cells):          # 空行 = 组分隔（如 AI PCB 的 核心/边缘/小厂）
            continue
        joined = "".join(cells)
        if any(w in joined for w in ("个股名称", "个股代码", "股票代码", "股票名称")):
            continue                # 表头
        if not re.sub(r"[\s:\-|]", "", joined):
            continue                # 分隔行
        code = next((c for c in cells if re.fullmatch(r"\d{6}", c)), None)
        name = ni = None
        for i, c in enumerate(cells):
            key = re.sub(r"[\s\-*]", "", c)
            if key and key in name_map and not re.fullmatch(r"\d{6}", c):
                name, ni = c, i
                break
        if name is None and code:
            for i, c in enumerate(cells):
                if c == code and i + 1 < len(cells) and cells[i + 1] and not re.fullmatch(r"\d{6}", cells[i + 1]):
                    name, ni = cells[i + 1], i + 1
                    break
        if name is None:
            continue                # 认不出成员（组标题 / 已退市）
        code = code or name_map.get(re.sub(r"[\s\-*]", "", name))
        if not code:
            continue
        biz = ""
        if ni is not None and ni + 1 < len(cells):
            nxt = cells[ni + 1]
            if nxt and not re.fullmatch(r"\d{6}", nxt) and nxt != code:
                biz = nxt
        zt = ""
        last = cells[-1] if cells else ""
        if re.fullmatch(r"\d+|-", last) and last != code:
            zt = "" if last == "-" else last
        if any(m["code"] == code for m in sub["members"]):
            continue
        sub["members"].append({"code": code, "name": name.strip(), "business": biz,
                               "zt2y": zt, "source": "md/rules.md", "weight": WEIGHTS["rules"]})
    return [c for c in tree if c["subs"]]


_ZT_ROW = re.compile(r"^\|\s*([^|<]+?)\s*<br>\s*(\d{6})\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")


def parse_recent(day):
    """当日 md 的 ## 涨停分析 → [{topic, cluster, code, name, board, pct, time, logic}]"""
    if not day:
        return []
    p = next((x for x in (ROOT / "md").glob(f"*/{day}.md")), None)
    if not p:
        return []
    out, topic, in_zt = [], None, False
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            in_zt = line.strip() == "## 涨停分析"
            topic = None
            continue
        if not in_zt:
            continue
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            topic = m.group(1).strip()
            continue
        if not topic or _norm(topic) in SKIP_TOPICS:
            continue
        m = _ZT_ROW.match(line)
        if not m:
            continue
        name, code, board, pct, tm, logic = m.groups()
        out.append({"date": day, "topic": topic, "cluster": canonical(topic),
                    "code": code, "name": name.strip(), "board": board.strip(),
                    "pct": pct.strip(), "time": tm.strip(), "logic": logic.strip(),
                    "source": "recent_zt", "weight": WEIGHTS["zt_recent"]})
    return out


def build(day=None):
    name_map = _name_map()
    tree = parse_rules(name_map)
    by_cluster = {c["cluster"]: c for c in tree}
    recent = parse_recent(day)
    for r in recent:      # 近期涨停里出现、基础地图没有的大簇 → 补空壳（source=recent_zt）
        if r["cluster"] not in by_cluster:
            c = {"cluster": r["cluster"], "direction": direction_of(r["cluster"]),
                 "aliases": aliases(r["cluster"]), "subs": []}
            tree.append(c)
            by_cluster[r["cluster"]] = c
    data = {
        "as_of": day,
        "source": "md/rules.md(基础地图, weight 2.5) + recent_zt(近期涨停, weight 4)",
        "weights": WEIGHTS,
        "directions": sorted({c["direction"] for c in tree}),
        "tree": tree,
        "recent": recent,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    global _DATA, _INDEX
    _DATA, _INDEX = None, None
    _write_links(data, day)
    return data


def _write_links(data, day):
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "ontology" / "knowledge"))
        from store import KnowledgeStore
        st = KnowledgeStore(ROOT / "downloads" / "ontology" / "ontology.db")
        try:
            for c in data["tree"]:
                cl = c["cluster"]
                st.link(f"dir:{c['direction']}", "has_cluster", f"cluster:{cl}",
                        {"as_of": day, "source": "md/rules.md", "weight": WEIGHTS["rules"]})
                for s in c["subs"]:
                    sb = f"{cl}>{s['sub']}"
                    st.link(f"cluster:{cl}", "has_sub", f"sub:{sb}",
                            {"as_of": day, "source": "md/rules.md", "weight": WEIGHTS["rules"]})
                    for m in s["members"]:
                        st.link(f"sub:{sb}", "has_member", f"stock:{m['code']}",
                                {"name": m["name"], "business": m["business"], "zt2y": m["zt2y"],
                                 "as_of": day, "source": m["source"], "weight": m["weight"]})
            for r in data["recent"]:
                st.link(f"cluster:{r['cluster']}", "recent_member", f"stock:{r['code']}",
                        {"name": r["name"], "board": r["board"], "pct": r["pct"], "time": r["time"],
                         "logic": r["logic"], "as_of": day, "source": "recent_zt", "weight": WEIGHTS["zt_recent"]})
        finally:
            st.close()
    except Exception as e:   # noqa: BLE001 — 知识库写失败不影响树本身
        print("knowledge_link 写入跳过:", repr(e)[:160])


def load(rebuild=False):
    global _DATA
    if _DATA is not None and not rebuild:
        return _DATA
    try:
        if rebuild:
            raise OSError
        _DATA = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _DATA = build()
    return _DATA


def _index():
    global _INDEX
    if _INDEX is None:
        idx = {}
        for c in load()["tree"]:
            for s in c["subs"]:
                for m in s["members"]:
                    idx.setdefault(m["code"], []).append((c["cluster"], s["sub"]))
        _INDEX = idx
    return _INDEX


def directions():
    return list(load().get("directions") or [])


def clusters(direction=None):
    return [c["cluster"] for c in load()["tree"]
            if direction is None or c["direction"] == direction]


def subclusters(cluster):
    c = next((x for x in load()["tree"] if x["cluster"] == canonical(cluster)), None)
    return [s["sub"] for s in c["subs"]] if c else []


def members(cluster, sub=None, include_recent=True, day=None):
    """大簇成员；sub 过滤子簇；include_recent=True 追加当日涨停新增成员（source=recent_zt）。"""
    cl = canonical(cluster)
    c = next((x for x in load()["tree"] if x["cluster"] == cl), None)
    if not c:
        return []
    out = []
    for s in c["subs"]:
        if sub and s["sub"] != _norm(sub):
            continue
        out += [dict(m, sub=s["sub"]) for m in s["members"]]
    if include_recent:
        rec = load().get("recent") or []
        if day:
            rec = [r for r in rec if r.get("date") == day]
        seen = {m["code"] for m in out}
        for r in rec:
            if r["cluster"] != cl or r["code"] in seen:
                continue
            if sub and not _recent_sub(r):
                continue
            out.append({"code": r["code"], "name": r["name"], "business": r.get("logic", ""),
                        "zt2y": "", "source": "recent_zt", "weight": WEIGHTS["zt_recent"],
                        "sub": _recent_sub(r)})
    return out


def _recent_sub(r):
    """近期涨停的原始题材若能落到某个子簇（如 固态电池>正极）就返回子簇名。"""
    c = next((x for x in load()["tree"] if x["cluster"] == r["cluster"]), None)
    if not c:
        return None
    t = _norm(r.get("topic"))
    for s in c["subs"]:
        if _norm(s["sub"]) == t or t in _norm(s["sub"]) or _norm(s["sub"]) in t:
            return s["sub"]
    if ">" in t:
        return t.split(">", 1)[1]
    return None


def of(code, day=None):
    """代码 → {code, direction, cluster, sub, source}；优先当日涨停，其次 rules 地图，最后 topology。"""
    code = str(code)
    rows = load().get("recent") or []
    for r in sorted(rows, key=lambda x: x.get("date") or "", reverse=True):
        if r["code"] == code and (day is None or r.get("date") == day):
            return {"code": code, "direction": direction_of(r["cluster"]),
                    "cluster": r["cluster"], "sub": _recent_sub(r), "source": "recent_zt"}
    hit = _index().get(code)
    if hit:
        cl, sub = hit[0]
        return {"code": code, "direction": direction_of(cl), "cluster": cl, "sub": sub,
                "source": "md/rules.md"}
    if day:
        p = MKT / day / "topology.jsonl"
        if p.exists():
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if str(r.get("c")) != code:
                    continue
                main = str(r.get("main") or "")
                if not main:
                    break
                if ">" in main:
                    cl, sub = main.split(">", 1)
                else:
                    cl, sub = main, r.get("sub") or None
                return {"code": code, "direction": direction_of(cl), "cluster": cl, "sub": sub,
                        "source": f"topology:{day}"}
    return {"code": code, "direction": "未分类", "cluster": None, "sub": None, "source": None}


def card(cluster):
    cl = canonical(cluster)
    c = next((x for x in load()["tree"] if x["cluster"] == cl), None)
    if not c:
        return ""
    lines = [f"{c['direction']} > {c['cluster']}"]
    for s in c["subs"]:
        names = [m["name"] for m in s["members"][:10]]
        if names:
            lines.append(f"  {s['sub']}: " + "/".join(names))
    return "\n".join(lines)


def cluster_pairs():
    """topology 用的旧格式 {代码: [(大簇, 子簇, 组)]}（组恒为空，保持字段兼容）。"""
    out = {}
    for c in load()["tree"]:
        for s in c["subs"]:
            for m in s["members"]:
                out.setdefault(m["code"], []).append((c["cluster"], s["sub"], ""))
    return out


def selftest():
    assert canonical("芯片产业链") == "半导体"
    assert canonical("AI 硬件") == "AI硬件"
    assert canonical("商业零售") == "商业百货"
    assert direction_of("半导体") == "科技"
    assert direction_of("固态电池") == "新能源"
    assert direction_of("商业百货") == "消费"
    d = build("2026-11-05")
    assert "刻蚀沉积涂胶" in subclusters("半导体"), subclusters("半导体")
    ms = members("半导体")
    assert len(ms) > 150, len(ms)
    assert any(m["name"] == "拓荆科技" for m in ms)
    ss = members("固态电池", "正极")
    assert ss, "固态电池>正极 没成员"
    o = of("002074", "2026-11-05")
    assert o["cluster"] == "固态电池", o
    rec = d["recent"]
    assert rec and all(r["cluster"] for r in rec)
    print(f"THEME_TREE SELFTEST PASS: {len(d['tree'])} 大簇 / "
          f"{sum(len(c['subs']) for c in d['tree'])} 子簇 / "
          f"{sum(len(s['members']) for c in d['tree'] for s in c['subs'])} 成员 / "
          f"{len(rec)} 近期涨停")
    print(card("固态电池"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--show", default=None, help="代码或大簇名")
    ap.add_argument("--date", default=None)
    a = ap.parse_args()
    if a.test:
        selftest()
    elif a.build:
        d = build(a.date)
        print(f"theme_tree: {len(d['tree'])} 大簇 / "
              f"{sum(len(c['subs']) for c in d['tree'])} 子簇 / "
              f"{sum(len(s['members']) for c in d['tree'] for s in c['subs'])} 成员 / "
              f"{len(d['recent'])} 近期涨停 → {OUT}")
    elif a.show:
        if re.fullmatch(r"\d{6}", a.show):
            print(json.dumps(of(a.show, a.date), ensure_ascii=False))
        else:
            print(card(a.show))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
