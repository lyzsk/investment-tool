# 能力 × 实体清单 v1（2026-11-07）

> 口径：先把“我们拥有什么（名词/实体）”和“我们干什么（动词/能力）”分开，再看每个交叉格子里现在有什么、该合并什么、什么是例外。
> 不按 L0~L5 分层；按 **DDD 实体/能力地图 + 采集连接器 + 交易引擎** 的成熟做法。
> 状态：✅ 已有且归位 · ⚠️ 有但需合并/参数化 · 🚫 显式例外 · ❌ 缺

## 1. 实体（我们拥有什么）

| # | 实体 | 我们有什么（数据/文件） | 主键 | 现状 |
|---|---|---|---|---|
| E1 | **Instrument** 标的 | `security_master`、转债列表、`global_security`、指数/期货/ETF | 6 位 code / symbol | ✅ |
| E2 | **Market Observation** 行情观测 | 3 秒盘口 `book_snap`、1 分钟 `kline_minute`、日线 `kline_day`、竞价、`tick_flow`、`mood`、`panel`、`global` | D + code + time | ✅ |
| E3 | **Theme / Sector / Topology** 题材/板块/拓扑 | `theme_tree.json`、`topology.jsonl`、`topology_hist`、板块/概念 | theme_id / code | ⚠️ 弱主键 |
| E4 | **Seat / LHB** 龙虎榜/席位 | `downloads/lhb/<日>/`、`lhb_stock/lhb_seat`、`youzi.json` | D + code + dept | ✅ |
| E5 | **Mentor / Ledger** 导师/账本 | MySQL `tzzb_record`（bs_leg/trade/nav/position）、`downloads/tzzb/` | ledger + time + code | ✅ |
| E6 | **Document / News / Video** 文档/新闻/视频 | `md/` 443 天、`cls`、`wechat/fage`、`bilibili` ASR/VLM、你的 K 线截图 | D + source | ⚠️ 非结构化 |
| E7 | **Feature / Context / Regime** 特征/情境/市况 | `indicators`、`regime_day`、五维 `dimensions`、`context_snapshot`、`stock_character` | D + code / subject | ⚠️ 刚起步 |
| E8 | **Sample / Rule / Case** 样本/规则/案例 | `samples.jsonl` 8,994、`rules.md`、`cases.md`、`negatives`、`case_record` | mentor + D + code | ✅ |
| E9 | **Signal / Decision** 信号/决策 | `signals.jsonl`（S/D 系列）、聚焦卡、`expect`、咨询 `slow03/04/06`、chain | D + time + id | ⚠️ 分散 |
| E10 | **Order / Fill / Position** 委托/成交/持仓 | paper books、你的 `snapshots`、`live_settle`、tzzb 持仓 | order_id / D + code | ⚠️ 无统一 fill |
| E11 | **Forecast / Review** 预测/复盘 | `forecast/ledger.db` 2,566、`plan_review`、`deviation`、`mentor_cards` | dedupe / D + id | ✅ |
| E12 | **Job / Run / Lineage** 任务/运行/血缘 | `source_manifest` 1,281、`DONE_*`、日志、consult 目录 | run_id / source_id | ⚠️ 不统一 |

## 2. 能力（我们干什么）

| # | 能力 | 定义 | 现有主力 | 目标 |
|---|---|---|---|---|
| C1 | **Collect** 采集 | 取得外部观测（不计算） | `collect_daily/minute/book/auction/mood/panel/global/open15`、`minute_live`、`fetch_lhb/fetch_tzzb/fetch_cls_*/fetch_quotes/fetch_bilibili` | 一个 job spec + 每源 adapter |
| C2 | **Store / Normalize** 标准化/入库 | 解析、统一单位、入库、软删、事务 | Java `MarketImport/LhbImport/TzzbRecord/MarkdownFormat/Ocr`、`kline_db`、`manual_backfill` | raw / derived 分开；Java 管 DB 写 |
| C3 | **Compute** 计算 | 从观测派生指标/因子/市况/题材/样本 | `refresh_factors`、`indicators`、`regime_day`、`topology`、`theme_tree`、`stock_character`、`samples_build`、`mentor_fingerprint` | 特征注册表 + 参数化 compute |
| C4 | **Query / Retrieve** 查询/检索 | 按 as-of 取数、相似案例、情境包 | `kline_db`、`q.py`、`context_pack`、`similar`、`case_retrieval`、`lhb_lib` | 统一 as-of API + 证据链 |
| C5 | **Decide** 决策 | 信号、聚焦卡、路由、咨询、结构化链 | `signals`、`premarket_focus`、`watch_seed`、`radar`、`mentor_consult`、`full_chain`、`chain` | 加 **regime→skill 路由**；不做跨风格辩论 |
| C6 | **Execute** 执行 | 委托、成交、持仓、纸面/实盘 | `dfcf/paper`（旧）、`live_settle`、`reconcile_fills`、order-skill、你的手动单 | 统一 order→fill（至少快照解析） |
| C7 | **Review** 复盘 | 计划/偏差/预测核销/评分 | `plan_review`、`deviation_review`、`forecast_ledger`、`kline_score`、`skill_score`、`mentor_cards`、viewer | 按 regime × skill 记分卡 |
| C8 | **Learn / Update** 学习/沉淀 | 样本、规则、反例、权重更新 | `distill_daily/history`、`samples_build`、`rule_health`、`rules_lint`、`neg_lib`、`thicken`、`onboard_mentor` | 核销结果回灌路由/权重 |

## 3. 能力 × 实体矩阵（代表模块，不是全部文件）

| 能力 \ 实体 | E1 标的 | E2 行情观测 | E3 题材/拓扑 | E4 席位/LHB | E5 导师/账本 | E6 文档/新闻 | E7 特征/情境 | E8 样本/规则 | E9 信号/决策 | E10 委托/成交 | E11 预测/复盘 | E12 运行/血缘 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **C1 Collect** | `collect_daily` `security_master` ✅ | `collect_*` `minute_live` `fetch_quotes` ⚠️ | —（从 md/涨停派生） | `fetch_lhb` ⚠️ | `fetch_tzzb` ✅ | cls/wechat/bilibili/截图 ⚠️ | —（派生） | — | — | 你的 snapshots ⚠️ | — | `source_register` ⚠️ |
| **C2 Store** | Java `MarketImport` ✅ | Java `MarketImport` + `kline_db` ✅ | `theme_tree`/`topology` 文件 ⚠️ | Java `LhbImport` ✅ | Java `TzzbRecord` ✅ | md/OCR/ASR 产物 ⚠️ | `store.py`/`context_snapshot` ⚠️ | `samples.jsonl`/`cases.md` ⚠️ | `signals.jsonl`/consult 目录 ⚠️ | paper books/snapshots ⚠️ | `forecast/ledger.db` ✅ | `source_manifest`/日志 ⚠️ |
| **C3 Compute** | — | `refresh_factors` `indicators` `signal_params` `regime_day` ✅ | `topology` `theme_tree` `theme_board` `stock_character` ⚠️ | `seat_profile` `mentor_overlap` ✅ | `mentor_fingerprint` `gen_tzzb_*` `samples_build` ✅ | `build_distill_pack` `theme_overlay` ⚠️ | `dimensions` `context_pack` `context_odds` `signal_odds` ✅ | `sample_lib` `neg_lib` `rule_health` ✅ | `decision_windows` `signals` `focus` ✅ | paper 撮合（旧）⚠️ | `kline_score` `skill_score` ✅ | 成本/TPM 估算 ⚠️ |
| **C4 Query** | Java `IndexConstituent/StockIndustry` ✅ | `kline_db` `q.py` `context_pack` ✅ | `theme_tree` API `topology.load` ✅ | `lhb_lib` `seat_profile` ✅ | `similar` `context_card` `mentor_scope` ✅ | —（无统一文档检索）❌ | `context_pack` `query.py` ✅ | `similar` `case_retrieval` `neg_lib` ✅ | `decision_pack` `signal_pack` ✅ | `holdings_ask` ⚠️ | `forecast.calib` viewer ⚠️ | `lineage`/`source_manifest` ⚠️ |
| **C5 Decide** | — | — | — | — | 选人 `mentor_select` ⚠️ | — | **regime→skill 路由** ❌ | 样本证据进 pack ✅ | `signals` `focus` `radar` `consult` `chain` ✅ | 仓位/单表建议 ⚠️ | 决策→预测 ⚠️ | — |
| **C6 Execute** | — | — | — | — | — | — | — | — | 06 挂单/order-skill ⚠️ | paper/手动/`live_settle` ⚠️ | 成交复盘 ⚠️ | — |
| **C7 Review** | — | — | — | — | 导师对照 viewer ✅ | — | — | — | `plan_review` `deviation` `buy_audit` ✅ | `reconcile_fills` ⚠️ | `forecast` `kline_score` `skill_score` `mentor_cards` ✅ | — |
| **C8 Learn** | — | — | — | — | `distill` `thicken` `onboard` ✅ | — | — | `rules_lint` `rule_health` `neg_lib` ✅ | — | — | 校准→路由/权重 ❌ | — |

## 4. 合并规则（按能力合并，参数区分）

### C1 Collect：一个入口 + 每源 adapter

```
collect(job = {
  dataset:  order_book | kline_day | kline_minute | auction | mood | panel | global |
            tick_flow | lhb | tzzb_leg | cls_news | wechat_article | bilibili_video | quote_snapshot
  mode:     realtime | history | backfill | repair
  scope:    codes[] / market / date_range
  source:   sina | tencent | eastmoney | ths | cls | baostock | wechat | bilibili
  sink:     file | db
  cadence:  once | 3s | 15s | 1min | hourly | daily
  priority: T0 执行票 / T1 持仓 / T2 候选 / T3 观察
  as_of / run_id / idempotency_key
})
```

- **合并候选**：`collect_daily`、`collect_minute`、`collect_open15`、`collect_mood`、`collect_panel`、`collect_global`、`minute_hist`、`backfill_history`、`backfill_global_daily`、`cb_minute_backfill`、`spread_event`、`fetch_lhb`、`fetch_tzzb`、`fetch_quotes`、`fetch_cls_*`、`fetch_bilibili`、`fetch_holders`。
- **保留独立 adapter**（同一能力、不同 SLA）：`collect_book`（3 秒常驻）、`collect_auction`（09:15~09:25 定时窗口）、`minute_live`（盘中合成）、`fetch_tzzb`（小时级、Java Handler）。
- **不并入**：OCR/ASR/VLM（`cls_image_ocr`、`process_video`、`kline_inbox`）是 L4 worker，不是采集；它们是采集后的“理解”步骤。

### C2 Store：raw / derived 分开

- **raw**：`downloads/market/<D>/`、`downloads/lhb/`、`downloads/tzzb/`、`downloads/cls/`、`downloads/bilibili/`、`scripts/dfcf/snapshots/`。
- **derived**：`downloads/ontology/`、`skills/*/persona/samples.jsonl`、`results/forecast/`、`results/_live/<D>/`。
- Java 管 DB 写/事务/软删；Python 只产文件。**唯一例外**：`index_constituents.py` 的 import（三张表单写者，见 §6）。

### C3 Compute：特征注册表

- 每个特征声明：`name / 输入 dataset / 公式或方法 / 粒度 / as_of 规则 / 版本 / owner`。
- 合并候选：`refresh_factors`、`indicators`、`regime_day`、`topology`、`theme_tree`、`stock_character`、`signal_params`、`signal_odds`、`context_odds`、`dimensions`、`samples_build`、`mentor_fingerprint`、`gen_tzzb_*`。
- **不合并**：`samples_build`（样本）和 `context_pack`（查询）不是同一能力；一个产样本，一个读情境。
- 关键区分：**指标/因子是 Compute，不是 Collect**；采集只保存原始观测，保证可重算。

### C4 Query：统一 as-of API

```
query(entity, keys, fields, as_of) -> {rows, available_at, source_id, trace_id}
retrieve.similar(mentor, context, as_of, n)
retrieve.cases(strategy, context, as_of, pos/neg)
```

- 合并候选：`q.py`、`kline_db`、`context_pack`、`similar`、`case_retrieval`、`lhb_lib`、`seat_profile`、`theme_tree` 查询、`topology.load`。
- 现在缺：**统一文档检索**（md/cls/wechat/bilibili 的自然语言查询）——只有关键词 grep，没有实体链接。

### C5 Decide：路由，不是辩论

- 现有：`signals`、`premarket_focus`、`watch_seed`、`radar`、`mentor_consult`、`full_chain`、`chain`。
- 缺：**regime → skill/风格** 的路由；选人现在靠近 20 日收益（`mentor_select`），不是情境条件。
- 原则：选中风格后跑该 skill 的 02→03→04→06；**不做跨风格多空辩论**（用户 11/7 明确）。

### C6 Execute：order → fill

- 现有：paper books（旧）、`live_settle`、`reconcile_fills`、order-skill、你的手动成交 txt。
- 缺：建议单 → 实际成交的关联（fill 价/量/时间/滑点/手续费/部分成交）。你手动执行时，至少把 `snapshots` 解析成 fill 事件并回填 order_id。

### C7 Review：按 regime × skill 记分卡

- 现有：`forecast_ledger`（2,566 条）、`plan_review`、`deviation`、`kline_score`、`skill_score`、`mentor_cards`。
- 缺：**条件记分卡**——同一 regime 下 router 选的 skill vs 固定最强 vs 不动；不是再证明 skill 有用（paperline 已证明）。

### C8 Learn：核销回灌

- 现有：`distill_daily/history`、`samples_build`、`rule_health`、`rules_lint`、`neg_lib`、`thicken`、`onboard_mentor`。
- 缺：预测核销 → 路由权重/选人权重；规则降级/换血已有人审流程，但没有自动写回 router。

## 5. 明确不合并（例外）

| 例外 | 原因 |
|---|---|
| `index_constituents.py` 的 import | 三张表唯一写者；增量/冻结/软删逻辑复杂，留 Python DB-writer 例外；build 也不进 Java |
| `lib/gpu_lock.py` | 跨语言共享锁文件，Java/Python 都要读 |
| `md/format-markdown.mjs` | 用户 11/7 定保留 Node worker（Prettier） |
| `cls_image_ocr.py` / `process_video.py` / `kline_inbox.py` | OCR/ASR/VLM worker，不是采集/计算 |
| `dfcf/paper` 旧执行器、`paper_line`、`chain` 旧回放 | legacy，先标记不删 |
| `aohong_alert_*` / `baiyang_alert_*` / `lingkang_auction_alert` 等 | 一次性/个股提醒工具，不进能力模块 |
| `test/` 探针、`temp/` | 非生产 |

## 6. 缺口（清单）

1. **Source 注册表**：source_id、协议、鉴权、限频、日预算、可靠性、owner；现在散在 `req_guard_sources.json` 和脚本里。
2. **Dataset schema**：字段、粒度、主键、as_of、mode、sink；现在靠文件约定。
3. **Job spec + Run log**：run_id、trace_id、幂等键、状态、耗时、失败分类；现在靠 DONE 文件和日志。
4. **raw/derived 分离**：`downloads/` 与 `ontology/samples/results` 边界要写死。
5. **语义层 DB**：entity/edge/as-of（外围/期货/板块/概念/股票/拓扑统一图）。
6. **统一 as-of 查询 API**：所有 repository 强制 as_of；回看=as_of 设到过去。
7. **Regime → skill 路由**：先用 `regime_day` 规则版，HMM 可选。
8. **条件记分卡**：router vs 固定 vs 不动，按 regime 分层。
9. **执行回报**：order→fill 关联（至少快照解析）。
10. **特征注册表**：name/公式/输入/版本/owner，防止“同指标多份实现”。

## 7. 迁移顺序（先清单，后代码）

1. **P0** 把本清单变成 `entities.yaml` / `datasets.yaml` / `sources.yaml`（只登记，不改代码）。
2. **P0** `collect` job spec + 3 个 adapter 试点（建议 lhb、global、mood），验证参数化。
3. **P1** raw/derived 目录边界 + `source_manifest` 扩到所有采集。
4. **P1** 统一 as-of 查询 API（先覆盖 kline/context/samples）。
5. **P2** 特征注册表 + compute 参数化（先 indicators/regime/theme）。
6. **P2** regime→skill 路由影子版（不辩论）。
7. **P3** 执行回报（order→fill）+ 条件记分卡。
8. **P3** legacy 归档（paper/chain/test）。

## 8. 不自信点

- 实体/能力边界有重叠：`theme_tree` 同时是 Compute 和 Store，`signals` 同时是 Compute 和 Decide；本清单按“主要归属”归类，落地时允许一个模块实现多个能力格。
- “合并采集”不等于“一个文件”：实时常驻、定时窗口、历史回补的 SLA 不同，必须保留独立 adapter。
- 指标/因子归 Compute 是我的判断；如果你的用法是“采集时顺手算好入库”，需要明确 as-of 和重算口径，否则会破坏血缘。
