# 项目完整认知（2026-11-07）

> 不是 PROJECT_GUIDE 的替代，而是“我理解这个项目是什么、你怎么用、现在缺什么、闭环怎么补”的系统性认知。
> 配套图：`docs/research/architecture/tech_arch_20261107.png`（技术架构）、`func_arch_20261107.png`（功能闭环）。
> 口径：只基于当前仓库、近两日产物和你的原话；不把推测写成事实。

## 1. 项目目的（一句话）

**把 14 位导师/UP 的真人腿与观点，变成一套“按市场情境调用合适风格、给出可执行策略、事后可核销、持续沉淀”的盘中决策系统。**
它不是“预测指数”的模型，也不是“多 agent 辩论”的玩具；核心资产是**导师真人腿 + 情境样本 + 复盘核销**，不是通用因子。

## 2. 你实际怎么用（昨天/前天）

### 11/05（周三）
- 盘中你在 `scripts/dfcf/snapshots/2026-11-05_午盘_用户自述.md` 里记了：东方海洋、阳光照明竞价反核 vs 大千生态 3 板打板；光洋股份低开卖飞（R30 低开≥4% 等第一波反抽/水上分批）。
- 盘后我们用 3 秒盘口、分钟、竞价、龙虎榜、K 线截图逐条核销；这正是“情境卡”而不是“收盘涨跌”的复盘方式。

### 11/06（周四）
- 主题是**东方字辈**：东方海洋、日出东方、九阳股份；你明确说“前面说过了”，核对卡不要重复同字辈。
- 盘中按需咨询 5 个 skill（土豆/含笑/刘忆青/桃哥/芷影），走完整版 02→03→04→06；你在手机上看结论，PC1 出表。
- 晚上做了：数据家底盘点（A~G）、hermes 切 deepseek-flash、核对卡路由/去重、架构讨论。
- 这说明你的真实用法是：**盘前看“今天该盯谁/用什么手法”，盘中问“这只票现在怎么做”，盘后核销“当时想得对不对”**；不是每天跑一遍全市场回测。

### 每日节奏
```
盘前：前夜 md/蒸馏 → expect/watch_seed → 09:00 聚焦卡 → 09:15 竞价推送
盘中：3 秒盘口 → signals → 微信/预设对话 → 按需 consult（选风格）→ 挂单/做 T
盘后：check md（cls/lhb/UP/tzzb/发哥）→ md → 复盘/偏差/核对卡 → forecast 核销
夜间：ontology → samples → theme_tree → plan_review → signal_params → 次日预案
```

## 3. 系统现状（家底）

- 数据：日线 8,077 只、分钟 1,228 只、3 秒盘口 693 只/日（同时点中位 34）、竞价全市场、龙虎榜 445 天、md 443 天、25 个导师账本/54,995 条真人腿、8,994 条情境样本、2,566 条预测。
- 后端：Spring Boot 163 个类（market/kline/cls/lhb/tzzb/bilibili/paper/reconcile/notify/ocr），Quartz Handler → Service → ProcessUtils → 脚本 → 文件 → ImportService 入库。
- 决策：live v2（signals/focus/theme_board/consult/planned）；不需要 paper v1/v2/v3，它们已停。
- 知识：ontology 事件 243k / 链接 523k、theme_tree、context_snapshot 1,735 条、forecast ledger、samples。

## 4. 架构（自上而下确定，自下而上搭建）

### 技术架构
```
Java Handler / Quartz / Cron / Claude / CLI
        ↓
api/tools.yaml + api/cli.py          # 模型只看工具清单
        ↓
services/<业务域>/<能力>             # market/lhb/mentor/document/theme/live/trade/review/kline
        ↓
engine/（collect/compute/query/decide/execute/review）  # 怎么跑
        ↓
ontology（实体/关系/as-of/血缘） + utils/config + 数据底座
        ↑
workers（AI/抓取，只通过契约调用）    legacy/tools（不参与运行）
```

### 功能闭环（10 阶段）
| 阶段 | 架构位置 | 现状 |
|---|---|---|
| 数据接入 | `services/*/collect` + `engine/collect` | 有，缺 source registry/job spec |
| 语义 | `ontology/` + `services/theme` | 部分（theme_tree/topology），缺 entity/edge DB |
| 时间 | `ontology` as_of + `engine/query` | 刚做 available_at，未贯穿全部派生数据 |
| 来源/冲突 | `ontology` lineage + `engine/collect` | source_manifest 1,281，缺冲突表 |
| 模型 | `workers/ai` + `services/*/compute` | 有，缺模型/提示词版本登记 |
| Agent | `services/live` + `engine/decide` | consult/chain 有，缺 regime→skill 路由 |
| 工具 | `api/tools.yaml` | **刚建**，26 个工具 |
| 验证 | `engine/review` + `services/review` | forecast 有，缺按决策端到端记分卡 |
| 反馈 | `engine/review` → `services/learn` | 缺核销回灌路由/权重 |
| 人工复核 | `api/cli` + `services/review` | 核对卡/回看有，未绑 decision_id |

**结论：架构能装下闭环，但闭环的“线”还没穿：语义/时间/来源冲突、工具契约、trace_id、反馈、人工复核绑 decision_id。**

## 5. 我理解的项目本质（认知）

1. **导师不是“多空观点源”，是“风格样本源”。** 他们风格不同，不能强行辩论；应做“情境→风格”的路由，选中后跑该风格的结构化链。
2. **数据不是瓶颈，组合层才是。** 原始数据够多；缺的是统一实体/时间/来源、统一查询、以及把数据变成决策的路由/编排/验证。
3. **用户要的是“今天该盯谁 + 这只票怎么做 + 事后对不对”。** 不是全市场预测，也不是每天重新证明 skill 有用；paperline 已证明“调沉淀知识 > 不动”。
4. **最强的资产是真人腿和情境样本**（55k 腿、8,994 样本）；规则是索引，样本才是概率底座。
5. **实盘隐私是硬边界**：成交/金额只进 `snapshots/`，md 只放股票名。
6. **盘中优先、零 token 先行、未批准不批量花 token**；机械层先跑，模型只在需要判断时介入。

## 6. 现在最该补的（按优先级）

1. **语义层 DB（entity/edge/as-of）**：外围/期货/板块/概念/股票/拓扑统一图；原始文件留证据层。
2. **regime→skill 路由**：先用 `regime_day` 规则版；选中风格后跑该 skill 现有 02→03→04→06。
3. **trace_id / DecisionTrace**：一次决策 = 数据快照 → context → 模型调用 → 决策 → 订单 → 成交 → 复盘 → 反馈；没有这条线，验证和反馈接不起来。
4. **条件记分卡**：router vs 固定最强 vs 不动，按 regime 分层；不是重新证明 skill 有用。
5. **工具契约**：`api/tools.yaml` 已建；补权限/幂等/成本/trace，模型只按清单调用。
6. **执行回报**：建议单→实际成交的 fill 关联（价/量/时间/滑点/部分成交）；手动执行至少解析 `snapshots`。
7. **物理搬迁**：`services` 门面已固定调用面；按域把旧实现搬入 `services/*/internal`，每域搬完跑 `api/cli.py` + entrypoint 验证。

## 7. 这次架构落地的状态（诚实）

- 已建：`api/`（tools.yaml + cli，26 工具）、`services/`（9 个业务域）、`engine/`（runner/job/asof/route/score）、`ontology/` 门面、`utils/`、`config/`。
- 已物理搬：`backfill_bilibili` → `services/document/bilibili_backfill`（state/index/logs 随迁；Java 3 处路径已改；`document.backfill_status` 可查 366 条待补）；`paper_v1/v2` → `legacy/`；`collect_book_extra.txt` → `config/`。
- 已物理搬（11/7 第二轮）：market/quotes/holders/rotation、lhb、mentor/tzzb、cls/bilibili/wechat/md、knowledge/ontology、live、hermes/lib/llm、dfcf（snapshots 隐私区留原路径）、kline_study、health、review、skills_ver、research；旧路径留兼容 wrapper，Java/计划任务不断。
- 暂留：`paper_line`、`chain`（check_md 旧 paper 工具仍引用）、`models/venv/temp`、`test/`（nightly 活跃探针）。
- 验证：440 个活跃 py `py_compile` 全过；`api/cli.py` 工具、`premarket_focus --dry`、`check_md --only lhb --dry`、`mentors --selftest`、`accounts.mjs` 通过。

## 8. 不自信点

- 具体目录树是合成，不是某个开源项目原样；原则（业务域→技术能力、ports/adapters、as-of）有成熟依据，但落地需按本项目验证。
- “paperline 已证明 skill > 不动”是 v1/v2 结论，v2 独立链上还要复核。
- regime 规则版可能把“分化”切得太粗；路由要先影子跑，不能直接上实盘。
- 语义层实体/边先控制在 6 类实体 + 8 类边，跑通再扩；不要过度设计。
