# 决策账本 v1：两根时钟 + 可编辑本体（2026-11-07）

> 参考：`C:\Users\admin\dev\utopia-main`。它把每条事实写成 **append-only 的双时钟账本**：
> `valid_from/valid_to` = 事实在世界里何时成立；`recorded_at/invalidated_at` = 我们何时知道 / 何时不再相信。
> 读侧分两个参数：`at`（世界）和 `as_of`（认知），不合并成一个滑块（decisions/0019）。
> 本体不是建议，是**写入契约**：关系签名不匹配就交换/丢弃谓词并留证据（0012）；新词进 proposal，不冒充关系（0010）。
> 矛盾指向上游，旧事实用结束日期关闭，不原地改（0020）；待人工点头的事实单独一张表（0018）。

## 1. 映射到我们的项目

我们现在的 `available_at` 只是**第二根时钟的一半**：数据什么时候可见。缺的是：

| 概念 | 我们已有 | 缺 |
|---|---|---|
| 世界时钟（事实何时成立） | K 线时间、盘口 `t`、竞价 `snapTime`、龙虎榜 `trade_date`、真人腿 `record_time` | 统一 `valid_from/valid_to`；题材/字辈/席位关系也有区间 |
| 记录时钟（我们何时知道） | `available_at`、`source_manifest.ingest_time`、文件 mtime | 统一 `recorded_at/invalidated_at`；修正/撤回用关闭，不覆盖 |
| 决策“为什么” | chain/consult 的 `evidence/stance/action/invalid_if/next_check` | 结构化 `decision` + `decision_input`（证据 ID + 两钟）+ 备选方案 |
| 决策“什么时候做的” | `pack.at`、consult 目录 mtime、`planned_state.at` | `planned_at / scheduled_for / triggered_at / decision_at / outcome_known_at` 分开 |
| 本体约束 | `dimensions.json`、`theme_tree`、`a_share_trading_rules` | 可编辑的 entity/relation/axiom；写入时校验，违规进 `ontology_violation` |

**一句话：chain 里有“为什么”的叙事，但没有“为什么”的账本；有“什么时候跑”的时间戳，但没有“计划/触发/决策/结果已知”四根时间。** 所以事后只能读故事，不能重放、不能归因、不能把“当时不知道”与“当时判断错”分开。

## 2. 决策账本 schema（SQLite，`results/decisions/ledger.db`）

```sql
-- 事实：世界时钟 + 记录时钟，append-only
CREATE TABLE fact (
  fact_id TEXT PRIMARY KEY,
  kind TEXT,              -- market_state/theme_member/signal/mentor_leg/lhb_seat/news/...
  subject TEXT,           -- code/theme/seat/mentor
  predicate TEXT,
  object TEXT,
  valid_from TEXT,        -- 世界时钟：事实何时开始成立
  valid_to TEXT,          -- 世界时钟：何时结束；NULL=未知/仍成立
  valid_precision TEXT,   -- year/month/day/minute/unknown
  attested_from TEXT,     -- 没有明确起始时的最早证据日（参考 utopia 0022）
  attested_to TEXT,
  recorded_at TEXT NOT NULL,   -- 记录时钟：我们何时写下它
  invalidated_at TEXT,         -- 记录时钟：我们何时不再相信/被替代
  source_id TEXT,
  confidence REAL,
  supersedes TEXT,
  proposed_predicate TEXT,     -- 本体没有这个词时，保留原话，不造关系
  evidence TEXT
);

-- 决策：为什么 + 什么时候
CREATE TABLE decision (
  decision_id TEXT PRIMARY KEY,
  trace_id TEXT,
  planned_at TEXT,        -- 预设是什么时候写的
  scheduled_for TEXT,     -- 预设计划几点跑
  triggered_at TEXT,      -- 实际几点开始跑
  decision_at TEXT NOT NULL,  -- 记录时钟：决策做出的时刻
  world_at TEXT NOT NULL,     -- 世界时钟：这个决策针对的市场时刻
  skill TEXT,
  regime TEXT,
  scope TEXT,
  action TEXT,            -- 选股/看多/看空/观察/不参与/下单
  stance TEXT,
  orders_json TEXT,
  invalid_if TEXT,        -- 事前写下的失效条件（可核销）
  next_check TEXT,
  confidence_raw TEXT,
  confidence_cap TEXT,
  backfilled INTEGER DEFAULT 0,
  outcome_known_at TEXT,  -- 结果何时已知（记录时钟）
  outcome_json TEXT,
  review_json TEXT
);

-- 决策引用了哪些事实：每条都带当时的两钟快照
CREATE TABLE decision_input (
  decision_id TEXT,
  fact_id TEXT,
  role TEXT,              -- evidence/counterevidence/context/sample/forecast
  weight REAL,
  recorded_at TEXT,       -- 引用时 fact 的记录时钟
  valid_from TEXT,
  valid_to TEXT,
  PRIMARY KEY (decision_id, fact_id, role)
);

-- 备选方案：chain 现在不记“为什么没选另一个 skill”
CREATE TABLE decision_alternative (
  decision_id TEXT,
  skill TEXT,
  status TEXT,            -- considered/rejected/not_run
  reason TEXT
);

-- 本体违规：不静默丢弃，进账本等人工审
CREATE TABLE ontology_violation (
  id INTEGER PRIMARY KEY,
  at TEXT,
  decision_id TEXT,
  rule TEXT,
  severity TEXT,          -- error/warn
  detail TEXT,
  resolved_at TEXT
);
```

## 3. 可编辑本体（`scripts/ontology/ontology.yaml`）

只做我们需要的 8~10 类实体、10~15 条关系，不建 OWL 推理机。

```yaml
entities:
  Stock: {key: code}
  Theme: {key: name}
  Seat: {key: dept_code}
  Mentor: {key: ledger}
  Fact: {key: fact_id}
  Decision: {key: decision_id}
  Order: {key: order_id}
  Fill: {key: fill_id}
relations:
  theme_contains_stock: {domain: Theme, range: Stock, world_clock: true}
  mentor_trades_stock:  {domain: Mentor, range: Stock, world_clock: true}
  decision_uses_fact:   {domain: Decision, range: Fact}
  decision_produces_order: {domain: Decision, range: Order}
  order_filled_by:      {domain: Order, range: Fill}
axioms:
  - id: no_future_fact
    when: decision_uses_fact
    check: fact.recorded_at <= decision.decision_at
    severity: error
  - id: no_stale_fact
    when: decision_uses_fact
    check: fact.invalidated_at is null or fact.invalidated_at > decision.decision_at
    severity: warn
  - id: order_needs_decision
    when: decision_produces_order
    check: order.decision_id == decision.decision_id
    severity: error
  - id: fill_needs_order
    when: order_filled_by
    check: fill.order_id == order.order_id and fill.recorded_at >= order.recorded_at
    severity: error
```

写入路径：
1. `decision.log()` 先校验每条 input：`fact.recorded_at <= decision.decision_at`；违规写 `ontology_violation`，决策标记 `suspect`，**不丢弃**。
2. 本体没有的词（新题材/新字辈/新打法）写 `proposed_predicate` / `proposal`，人工点头后才进本体；不自动造 `related_to`。
3. 修正/撤回：不 UPDATE 原行，写新行 + `supersedes`，旧行 `invalidated_at=now`；读侧按 `held_at(T)` 回放。
4. 待人工点头的决策/事实单独 `pending` 表，不进主账本（参考 utopia 0018）。

## 4. chain/consult 怎么接（不改链，先包一层）

- `mentor_consult` 的 slow06/04/03 输出已经有 `evidence/stance/action/invalid_if/next_check/confidence`；在 `record_consult` 落盘时额外写：
  - `decision` 行：`decision_at`=文件写完时刻；`world_at`=pack.at；`triggered_at`=会话开始；`planned_at`=任务配置 mtime；`scheduled_for`=task.time；
  - `decision_input`：从 pack 的 evidence/context/samples 抽 fact_id；没有 ID 的文本证据用 `hash(source_id+text)` 生成稳定 ID；
  - `decision_alternative`：04 的 candidates 中未选中的方向、以及路由候选里没选的 skill。
- `planned_dialogues`：`planned_at`（任务配置文件 mtime）、`scheduled_for`（task.time）、`triggered_at`（run_due 实际时刻）、`decision_at`（slow06 完成）；比较延迟。
- `premarket_focus`：决策 = 今天盯哪几只；`invalid_if` = 每只的失效点；`outcome` = 次日/收盘表现；`review` = 对/错/未触发。
- `signals`：信号是**观测**不是决策；写 `fact(kind=signal)`，决策引用它。
- `forecast_ledger`：加 `valid_from/valid_to/recorded_at/outcome_known_at`；`put` 改 append-only（同 dedupe 新版本 + supersedes），不原地 UPDATE。

## 5. 怎么让未来更好（闭环）

### 5.1 两个查询

- `decision.why(id)`：返回证据图（fact + 两钟 + source + 当时是否已失效/冲突）。
- `decision.replay(id, at=world_at, as_of=decision_at)`：用**认知时钟**回放到决策时刻，重建当时可见的 facts；再跑一次同一 skill / 备选 skill，比较。
  - `at` 与 `as_of` 分开：`at` 是世界时刻，`as_of` 是我们当时知道多少；不合并。

### 5.2 归因分类（写进 `review_json`）

| 类别 | 判定 |
|---|---|
| `future_leak` | 引用了 `recorded_at > decision_at` 的事实（本体应直接拦） |
| `stale_fact` | 引用的事实 `invalidated_at <= decision_at` |
| `conflict_unresolved` | 两个 source 对同一事实冲突，决策只取了一个且没标 |
| `missing_fact` | 回放显示：若当时有某事实，决策会变 |
| `route_error` | 选错 skill/风格（regime 匹配错） |
| `timing_error` | 方向对，但触发/下单时机错（planned vs triggered 延迟、盘口窗口错过） |
| `execution_error` | 决策对，成交滑点/未成交/部分成交 |
| `regime_error` | 市况分类错（冰点/修复/分化判错） |

### 5.3 反馈到路由/权重

- 每个 `decision` 结算后写 `outcome`；按 `regime × skill × cause` 聚合，得到：
  - 该 regime 下哪个 skill 的决策质量高；
  - 失败主要是 future_leak/stale/conflict（数据层）还是 route/timing（决策层）；
- 路由 v0（`engine/decide/route.py`）现在只用 forecast 命中率；接上 decision ledger 后改为：
  **regime → skill 的先验 + 该 regime 的历史决策质量 + 数据新鲜度惩罚**。
- 每周人工审：高不确定/高冲突/新情境的 decisions 进 review queue；用户改本体/规则，版本化记录（参考 utopia rule history 0060）。

### 5.4 本体成长

- 新题材/字辈/席位/打法：decision 里出现但本体没有 → `proposal`；人工点头 → 新 entity/relation；下一批决策使用。
- 关系签名：如 `mentor_trades_stock` 只能 Mentor→Stock；模型写反了就修正/丢弃并留 `direction_corrected`（参考 utopia 0012）。
- 矛盾：新事实与旧事实冲突，不覆盖；旧行 `valid_to` 关闭 + `invalidated_at`，新行 `supersedes`；冲突进 review。

## 6. 实施顺序

1. **P0（零 token）**：`decision_ledger.py` + schema + `ontology.yaml` + `decision.log/why`；先接 `mentor_consult`、`planned_dialogues`、`premarket_focus`，只记录不改行为。
2. **P0**：`forecast_ledger` 加两钟字段 + append-only 版本；回填历史 consult（36 个目录）标 `backfilled=1`。
3. **P1**：`decision.replay` + `ontology_violation` 报告；先查 `future_leak`/`stale_fact`/`conflict` 三类。
4. **P1**：`review_json` 归因 + `regime × skill` 记分卡；接 `engine/decide/route.py`。
5. **P2**：人工 review queue（决策卡绑定 decision_id）；本体编辑版本化。
6. **P2**：用 replay 做 prompt/规则 A/B；只改有归因证据的环节。

## 7. 不做什么 / 风险

- 不建完整 OWL 推理机；8~10 实体、10~15 关系、5~8 条 axiom 足够。
- 不把 chain 的叙事文本硬解析成“事实”；先抽 evidence ID/引用，解析不了就保留原文 + `proposed_predicate`。
- 不把 `planned_at` 和 `decision_at` 合并；延迟本身是 `timing_error` 的证据。
- 不把 `at`（世界）和 `as_of`（认知）合并成一个时间参数。
- 历史回填只能标 `backfilled=1`，不能假装当时就知道；回放时默认排除 `backfilled` 或单独展示。
- 决策账本引用你的成交/持仓，放 `results/decisions/`（gitignore），不进 md。

## 8. 与 utopia 的对应

| utopia | 我们 |
|---|---|
| `facts.valid_from/valid_to` + `recorded_at/invalidated_at`（0003/0019） | `fact` 两钟 + `decision` 两钟 |
| `held_at(T)` 读侧回放（0019） | `decision.replay(as_of=decision_at)` |
| 本体签名/方向修正（0012） | `ontology.yaml` relation domain/range + violation |
| 未入本体保留 `proposed_predicate`（0010） | 新题材/字辈/打法 proposal，不造 `related_to` |
| 矛盾指向上游、旧事实关闭（0020） | `supersedes` + `invalid_to` + review |
| 待人工点头 `pending_facts`（0018） | `pending_decision` / review queue |
| 规则定义历史（0060） | 本体/规则版本化 |

**一句话：我们不需要 utopia 的知识图谱规模，只需要它的记账纪律——两根时钟、append-only、本体约束、人工复核。** 这样“当时为什么决策”和“我们什么时候才知道”才能分开回答，未来的路由/规则才有可归因的反馈。
