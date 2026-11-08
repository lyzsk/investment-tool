# scripts 架构（按用户想法：业务能力 → 技术能力）v1 · 2026-11-07

> 原则：**业务能力在前，技术能力在后；高内聚低耦合；模型调用只看工具清单，不扫脚本。**
> 镜像 Spring Boot：`cn.sichu.<业务域>/controller|service|mapper|handler`；scripts 用 `services/<业务域>/<技术能力>/`。
> 配套：能力×实体清单 `docs/research/architecture/capability_entity_map_20261107.md`；分层/搬家约定 `docs/research/architecture/ARCHITECTURE.md`。

## 1. 顶层目录

```
scripts/
  api/                 # 对外入口 + 工具清单（模型只读这里）
    tools.yaml         # 工具名/参数/返回/as_of/权限/幂等键
    cli/               # 人工/定时 CLI 入口（薄）
    http/              # 需要时再加；没有就不建
  config/              # 配置（路径/源/限频/预算/模型）
  engine/              # 跨业务域的可复用执行框架（怎么跑）
    collect/           # job spec 校验、调度、限频/预算、source registry、sink、adapter 接口、run log
    compute/           # 特征注册表、依赖 DAG、as-of 规则
    query/             # as-of 查询框架、证据链
    decide/            # regime→skill 路由、chain runner、组合约束（不做跨风格辩论）
    execute/           # order→fill、paper/实盘、撮合接口
    review/            # forecast 核销、scorecard、归因
  ontology/            # 语义层：entity/edge/as-of（外围/期货/板块/概念/股票/拓扑）
  services/            # 业务域（高内聚）；每个域内部再按技术能力分
    market/            # 行情：盘口/指数/日线/分钟/竞价/情绪/外围
    lhb/               # 龙虎榜/席位
    mentor/            # 导师/账本/腿/样本/规则/案例
    document/          # md/财联社/公众号/B站/截图
    theme/             # 题材/板块/概念/拓扑
    live/              # 信号/聚焦卡/盯盘池/咨询/chain
    trade/             # 委托/成交/持仓/paper/实盘快照
    review/            # 每日复盘/偏差/预测/评分
  workers/             # 重活，不是业务：ai(asr/vlm/ocr/llm) + fetch(node 抓取)
  legacy/              # 旧 paper_line/dfcf/paper/chain/test（只读归档）
  tools/               # 一次性工具/个股提醒
```

## 2. 业务域内部：技术能力

以 `services/market/` 为例：

```
services/market/
  entry/               # L0：CLI/定时入口，只做参数/校验/调用
  collect/             # 域内采集 adapter：sina/tencent/em（调 engine/collect）
  compute/             # 域内计算：indicators/regime/topology/stock_character
  store/               # 域内落盘/入库（调 engine/store 或 Java import）
  query/               # 域内查询：bars/context
  service/             # 域内编排（多步任务）
  repo/                # 域内 DB/文件适配
```

规则：**entry 只做参数；service 编排；collect/compute/query 是可复用能力；repo 只读写。**
每个域只暴露 `service/` 的公开函数给别的域；域之间不直接 import `collect/compute/repo`。

## 3. engine 与 services 的分工

| 层 | 回答的问题 | 例子 |
|---|---|---|
| `engine/collect` | **怎么跑采集**：job spec、调度、限频、sink、adapter 接口 | `run(job)` |
| `services/market/collect` | **采什么**：盘口/指数/日线的源与解析 | `order_book(job)` |
| `engine/compute` | **怎么算**：特征注册、依赖、as-of | `run(feature, inputs)` |
| `services/mentor/compute` | **算什么**：导师样本/指纹/画像 | `samples(ledger)` |
| `engine/decide` | **怎么决策**：regime 路由、chain、组合约束 | `route(regime) -> skills` |
| `services/live/decide` | **决策什么**：信号/聚焦/咨询 | `focus(day)` |
| `engine/execute` | **怎么执行**：order→fill、撮合 | `match(order)` |
| `services/trade/execute` | **执行什么**：paper/实盘快照 | `settle(day)` |
| `engine/review` | **怎么评**：核销/记分卡/归因 | `score(regime, skill)` |
| `services/review` | **评什么**：每日复盘/偏差 | `daily(day)` |

一句话：**engine = 怎么跑；services = 跑什么。** 不要把业务规则塞进 engine，也不要把调度/限频塞进 service。

## 4. 模型调用：只读 tools.yaml

```yaml
tools:
  - name: market.collect
    params: {dataset: str, mode: realtime|history|backfill, scope: list|market, source: str, sink: file|db}
    returns: {run_id, rows, quality}
    as_of: required
    idempotency: run_id
  - name: market.compute
    params: {feature: str, scope: list|market, as_of: date}
    returns: {rows, version}
  - name: mentor.query
    params: {kind: similar|cases, context: object, as_of: date, n: int}
    returns: {items, evidence}
  - name: live.decide
    params: {regime: object, skills: list, scope: list}
    returns: {strategy, orders, invalid_if}
  - name: review.score
    params: {regime: str, skill: str, from: date, to: date}
    returns: {n, hit, pnl_proxy, baseline}
```

模型只看到 `market.collect / market.compute / mentor.query / live.decide / review.score`；不需要知道 adapter 在哪个文件。

## 5. 依赖方向

```
api → services → engine → ontology / utils / config
workers ← services / engine 通过 CLI/HTTP 契约调用
ontology → 只依赖 utils/config，不 import services
utils/config → 不 import 任何业务
legacy/tools → 不被任何层 import
```

- `services` 之间只走对方 `service/` 公开函数；不许 import 对方 `collect/compute/repo`。
- `engine` 不许 import `services`（engine 是框架，业务通过参数/回调注入）。
- `api` 不许写业务；只做参数校验、工具路由、返回格式化。
- `workers` 不许被 import；只能被进程调用，返回 JSON。

## 6. 现有脚本映射（试点范围）

| 新位置 | 现有脚本（代表） |
|---|---|
| `services/market/collect/` | `collect_daily.mjs`、`collect_minute.py`、`collect_book.py`、`collect_auction.py`、`collect_mood.py`、`collect_panel.py`、`collect_global.py`、`minute_live.py`、`fetch_quotes.mjs` |
| `services/market/compute/` | `refresh_factors.py`、`indicators.mjs`、`regime_day.py`、`stock_character.py`、`signal_params.py`、`signal_odds.py` |
| `services/lhb/` | `fetch_lhb.mjs`、`lhb_lib.py`、`seat_profile.py`、`mentor_overlap.py` |
| `services/mentor/` | `fetch_tzzb.mjs`、`gen_tzzb_*`、`mentor_fingerprint.py`、`samples_build.py`、`similar.py`、`context_card.py` |
| `services/document/` | `fetch_cls_*`、`cls_image_ocr.py`、`fill_cls_md.py`、`wechat/fage`、`bilibili/*`、`kline_inbox.py` |
| `services/theme/` | `theme_tree.py`、`theme_board.py`、`topo_sources.py`、`topology.py` |
| `services/live/` | `signals.py`、`premarket_focus.py`、`watch_seed.py`、`radar.py`、`mentor_consult.py`、`full_chain.py`、`chain/` |
| `services/trade/` | `paper_line/`（旧）、`dfcf/paper/`（旧）、`live_settle.py`、`reconcile_fills.py`、order-skill |
| `services/review/` | `plan_review.py`、`deviation_review.py`、`forecast_ledger`、`kline_score.py`、`skill_score.py`、`mentor_cards.py`、`replay_viewer.py` |
| `engine/collect/` | 从 `collect_*`/`fetch_*` 抽 job spec、限频、sink、adapter 接口 |
| `engine/decide/` | 从 `mentor_select`/`consult_config`/`full_chain` 抽 router/chain runner |
| `ontology/` | `theme_tree`、`topology`、`source_manifest`、entity/edge/as-of |
| `workers/ai/` | `process_video.py`、`cls_image_ocr.py`、`kline_study` 的图像/模型部分 |
| `workers/fetch/` | Node 抓取：B站/东财/同花顺/财联社 |

## 7. 迁移顺序

1. **P0（只登记，不搬）**：`api/tools.yaml` 雏形（8~10 个工具）、`config/`、`ontology/` 的实体/边 schema、`engine/collect` 接口。
2. **P1（试点）**：`services/lhb/` + `services/market/` 的 collect 三件（lhb、global、mood），验证 job spec + adapter；旧路径留 wrapper，Java/CLI 不改。
3. **P2**：`services/mentor/`、`services/document/`、`services/theme/`；`engine/compute` + 特征注册表。
4. **P3**：`services/live/`、`services/trade/`、`services/review/`；`engine/decide` 的 router 影子。
5. **P4**：`legacy/` 归档（paper/chain/test）。

每一步都加 wrapper（旧 import → 新模块），保证 Java Handler/CLI/定时任务不断；跑通再删旧文件。

## 8. 不做什么

- 不把 `services/` 做成扁平大目录；必须按业务域分。
- 不把 `engine/` 做成“所有核心逻辑”的垃圾场；只放可复用框架。
- 不把采集和计算混在一起；指标/因子是 Compute，不是 Collect。
- 不把 `api/` 写成业务；它只做参数/路由/返回。
- 不把 AI/抓取 worker 塞进 services；它们只通过契约被调用。
- 不为了目录好看一次性搬 485 个文件；先试点、留 wrapper。
