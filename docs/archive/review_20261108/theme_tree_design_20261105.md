# theme_tree 设计（2026-11-05 用户定层级）

## 层级：方向 → 大簇 → 子簇 → 成员

- **方向**（最上层）：科技 / 消费 / 新能源 / 医药 / 周期 / …（例：`科技` 在 `半导体` 之上）
- **大簇**：半导体（= 芯片产业链）/ 固态电池 / 机器人 / 传媒 / 商业百货 / 冰雪 / 光伏 / …
- **子簇**：用 `md/rules.md` 的细分方向（例）：
  - 半导体：设计 / 制造 / 封测 / 设备 / 材料
  - 固态电池：电芯 / 电解质 / 硫化锂 / 设备 / 正极 / 负极 / 铜箔膜
  - 机器人：本体 / 减速器 / 丝杠 / 电机 / 传感器 / 灵巧手
  - 传媒：影视 / 短剧 / AI漫剧 / 出版
  - 商业百货：百货 / 超市 / 免税
  - 冰雪：旅游 / 设备 / 服装
- **成员**：代码 / 名称 / 业务 / 2 年涨停数

## 来源与权重（用户 11/05 口径）

- `md/rules.md` = **基础地图**（1~2 年前，但细分方向仍可用；新炒作只增减部分成员/子簇）。
- **近期涨停分析 = 最高权重**（topology 的配比 涨停:rules:统计:旧 = **4 : 2.5 : 2.5 : 0.5**）。
- 每条记录必须带 `source` / `as_of` / `weight` / `confidence`；新炒作标记 `source="recent_zt"`，旧地图标 `source="md/rules.md"`。
- **不硬造**：没有 rules.md 树的大簇（机器人/传媒/商业百货/冰雪）先用近期涨停 + 东财行业/申万补；缺子簇就只到大簇。

## canonical / alias（每个层级都要有）

- **方向**：`科技`（在半导体之上）；`消费`（在商业百货/食品/家电之上）；`新能源`（在光伏/风电/固态之上）……
- **大簇**：`芯片产业链` = `半导体`（同一个大簇，两个叫法）；`文化传媒` = `传媒`；`商业零售` = `商业百货`；`冰雪产业` = `冰雪`。
- **子簇**：`固态电池>正极`（topology 的 main/sub）= 大簇 `固态电池` / 子簇 `正极`；`半导体>设备` 等。
- **成员**：别名/昵称（stock_aliases/glossary/发哥昵称）挂到成员上。

## v1 结构

```json
{
  "direction": "科技",
  "cluster": "半导体",
  "aliases": ["芯片产业链", "半导体", "芯片"],
  "sub": "设备",
  "members": [
    {"code": "688072", "name": "拓荆科技", "business": "半导体设备", "zt2y": 3}
  ],
  "source": "md/rules.md + 2026-11-05 涨停分析",
  "as_of": "2026-11-05",
  "weights": {"zt_recent": 4, "rules": 2.5, "stat": 2.5, "old": 0.5},
  "confidence": "候选"
}
```

- 存储：`theme_tree.json`（结构化）+ `ontology.db` 的 `knowledge_link`（`direction`/`cluster`/`sub`/`member` 边，meta 带上 `source/as_of/weight`）。
- API：`scripts/ontology/knowledge/theme_tree.py`：`direction_of(code)` / `cluster_of(code)` / `sub_of(code)` / `members(cluster, sub)` / `aliases(name)` / `canonical(name)` / `card(cluster)`。
- `topology.py` 的 `main`/`sub` 映射到 `cluster`/`sub`；主题面板、自选整理、决策包、模型都读同一份。

## 待办

1. 建 `theme_tree.json`（从 md/rules.md 抽 大簇/子簇/成员，带 source/as_of/weight）。
2. 把 11/05 的近期涨停（光伏/传媒/商业百货/冰雪/固态/机器人/半导体/黄金）并入，标 `recent_zt`。
3. `knowledge_link` 写入 + `theme_tree.py` API。
4. `topology.py` 改读 theme_tree（不再自己解析 rules.md）。
5. 主题面板/自选整理/决策包接 API。
