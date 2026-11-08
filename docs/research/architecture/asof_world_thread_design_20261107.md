# 同一世界 · 决策线程（ASOF-WORLD-THREAD）设计

2026-11-07 · 用户令：先改架构思维，再动代码。

## 0. 一句话

模型每次被叫醒，只拿到**一个 as_of 的世界快照**：`memory`（T-1 及更早，完整、不可变、是我们的记忆/纪律/打法）和 `now`（T 日 ≤ as_of 的实时层）分开；每个值带 `t / source / available_at / age_s`；上一次决策作为 `thread` 带入，并给出两次快照之间的**实际值变化**；06 输出落到决策线程并注册 `invalid_if / next_check`，由机械触发器在条件破位时叫醒下一次决策。实盘、复盘、skill 沉淀三层共用这一套时间语义。

---

## 1. 11/06 暴露的不是四个缺口，是三个断层

### 1.1 数据断层：同一个“09:41”有三套市况

| 消费者 | 实际数据 | 时间 | 标签问题 |
|---|---|---|---|
| `02.md` 的 `market_state.market` | 涨停 85 / 上涨 4506 / 均值 +2.41 / 高潮 | **11-05 收盘**（context_snapshot `available_at=11-06 00:39:19`） | `as_of` 写成 `2026-11-06T09:41:01`，模型会当成现在 |
| `01_facts.md` 候选表 | 002708 19.970、涨停 11 / 上涨 365 | 09:35:00 的 3 秒盘口现合成 | 表里写“1分钟线”，没标“由 3 秒现合成” |
| `live02` | 涨停 14 / 上涨 434 / 均值 −2.19 | 09:41:01 mood | 只有 `freshness`，没有和 memory 对照 |

**结论**：不是模型“感觉不到市场变化”，是同一个包里同时塞了 T-1 收盘、09:35 快照、09:41 快照；而且最像“现在”的 `market_state.as_of` 恰恰是 T-1 数据。

### 1.2 分钟线断层：不是“没有数据”，是“没有主人 + 没有健康 + 三个口径”

- `minute_live.py` 只被 `check_md_daily.py --only mix` 的 `--ensure` 拉起；**live v2 runtime（`runtime.py`）只拉 signals + push_bus，不拉 minute_live**。
- `--ensure` 用 `scripts/temp/minute_live.pid` + `tasklist` 判活，pid 不校验命令行、退出不清理；拉起后没有心跳、没有健康检查，失败是静默的。
- `levels` 读 MySQL `investment_market.kline_minute`（15:44 才入库）；`facts01` 读 `book_snap` 现合成；`kline_reader/board_state` 读 `kline_minute_live`；三个消费者三个口径。
- 11/06 09:35 的 facts01 用 19.970（3 秒合成）；当天 `kline_minute_live` 的 09:35 bar 收盘是 19.91。**如果 live 文件当时存在且被读到，facts01 应该是 19.91** → 当时没有可用的 live 文件。
- 15:02 的“文件创建时间”是假线索：`minute_live.write()` 每分钟 `os.replace` 整文件重写，NTFS 的 birth time 会被刷新到最后一次替换，不能用来判断第一次落盘。

**诚实边界**：当天具体是“没拉起 / 拉起后崩 / pid 锁误判”三者中的哪一个，现有日志无法区分（脚本无心跳、无启动日志、无错误落盘）。所以先补可观测性，再谈“保证有”。

### 1.3 想法断层：09:41 的决策，09:45:30 才送达，09:43 就已经失效

- 11/06 只有一条 `liuyiqing × 002708` 预设：`0910?` 实际是 `09:40` 的 `0940_liuyiqing_gap_default_1106`，09:41:01 启动，09:45:30 才写 `slow06.json`。
- 09:35 没有这只票的链；09:45 没有第二次调用。图上“09:45 的想法”是编的。
- 09:41 决策自己写：`从今日高回落 ≥2.93% 或跌破均价线 = 反抽结束`。09:43:24 价格 19.65、跌破均价约 19.93，**两条都成立**；系统没有任何反应。
- `record_consult` 把 `decision_at` 写成完成时刻 `now`，`world_at` 才是 `pack.at`；`_prev_decision` 又按 `decision_at` 查 → 即使 09:46 再问，也很难把 09:41 那条当成“上一次想法”。
- `_since_prev` 只读 `kline_minute.jsonl`（收盘后才有），09:45 必然是 0 根。
- “chain 没有实际输出”的根因不是模型不干活：**预设是固定时刻一次性；没有 trigger bus；06 只是 candidate，没有线程消费者**。`LIVELINE_MODEL=0` 时信号也不会叫醒链。

### 1.4 沉淀同病：样本卡的“五维”是收盘后的标签，不是 first_t 可见的情境

- `scripts/services/mentor/internal/samples_build.py`：`dims, feat = DM.build(day, code)`，`first_t` 只记录、不参与情境计算。
- `dimensions.market_stage(day)` 用 `mood.jsonl` 的**最后一行**（收盘涨跌家数/涨停数）；`dimensions.build` 的 `mood = moods[-1]` 也是收盘；`position` 用收盘 mood 里的板高；`mainline_role` 用收盘 `up` 列表。
- `trend_pattern(code, day)` 用 `downloads/quotes/daily/<code>.json` 里 `d <= day` 的日线 —— 包含当天日线（10/27 已出过“盘中日线缓存被写”事故）。
- 样本的 `today` 字段存的是**全天 OHLC**；`next` 是次日结果。它们和情境放在同一个对象里，模型很容易把“结果”当“当时可见”。
- 结果：规则学的是“收盘后事后情境”，相似样本匹配的是“收盘同 regime”，不是“09:32 同情境”。这比 live 的 15 分钟断层更隐蔽，因为它发生在晚上、没人当场对账。

---

## 2. 设计原则（先立规矩，再写代码）

1. **一个 as_of 切断所有输入**：任何进入决策的数据必须满足 `recorded_at / available_at <= as_of`；`world_at` 可以早于 as_of（事件发生时间），但不能晚。未来数据不是“忽略”，是**硬失败**（lint 报错）。
2. **两层世界**：`memory`（T-1 及更早，完整、不可变、带 available_at，是记忆/纪律/打法）与 `now`（T 日，部分、刷新、每个源带 t/age/source）。冲突时以 `now` 为准，但必须把差异写出来。
3. **每个值带 provenance**：`{value, t, source, available_at, age_s, stale}`；缺失写 `missing`，不补、不猜、不把合成值写成原始值。
4. **一次决策 = 一条 thread**：`snapshot_id + prev_decision_id + since_prev`；决策时间（world cutoff）与送达时间（recorded_at）分开；输出持久化、可观察、可回放。
5. **事件触发再决策，不搞固定时刻重复调用**：机械失效提醒零 token；模型重判有预算、有上限、有审批。
6. **沉淀与实盘同一套 as-of**：样本卡在 `first_t` 切断，`situation` 与 `outcome` 分开；旧样本数据不够就标 `daily_only`，不假装有盘中情境。
7. **可观测性先于功能**：任何“保证有”的 live 数据，必须有 heartbeat + health + 失败落盘；没有健康检查的“保证”不算保证。

---

## 3. 组件与契约

### 3.1 WorldSnapshot（唯一入口）

位置：`scripts/engine/query/world.py`（跨域编排；调用 market/knowledge/liveline 的只读接口）。
**实现落位（11/7 P0）**：当前在 `scripts/services/liveline/runtime/world_snapshot.py`（与 consult 同层，避免 L2→L5 import chain）；后续稳定后再抽 `engine/query/world.py`。
对外：`snapshot(day, at, code=None) -> dict`，同时落盘 `results/_live/<day>/world/<at>.json`，`snapshot_id = sha1(canonical_json)`。

```json
{
  "snapshot_id": "sha1:...",
  "as_of": "2026-11-06T09:41:01",
  "clock": {"phase": "连续竞价", "day": "2026-11-06"},
  "now": {
    "index": {"value": {...}, "t": "09:41:00", "source": "index_snap.jsonl", "age_s": 1, "stale": false},
    "mood": {"value": {"zt": 14, "rise": 434, "avg": -2.19}, "t": "09:41:01", "source": "mood.jsonl", "age_s": 0, "stale": false},
    "book": {"002708": {"p": 20.26, "avg": 19.9489, "day_high": 20.36, "day_low": 19.50, "t": "09:41:00", "source": "book_snap.jsonl", "age_s": 1}},
    "minute": {"002708": {"bars": [...], "last_bar": "09:40:00", "last_close": 20.25, "source": "kline_minute_live.jsonl", "quality": "live"}},
    "signals": {"002708": {"count": 12, "last": {"t": "09:40:51", "sig": "S7", "px": 20.36}, "by_type": {"S1": 1, "S7": 1}},
                "market": {"counts_by_type": {"S2": 483, "S7": 128}, "top": [...]}},
    "themes": {"t": "10:27:17", "source": "mood.jsonl", "age_s": 163, "stale": false,
               "ranked_exact": [{"rank": 1, "theme": "绿电", "n": 3, "max_board": 1, "members": [...]}, ...],
               "ranked_concepts": [{"rank": 1, "concept": "光伏", "n": 6, "max_board": 5, "members": [...]}, ...],
               "n_exact": 12, "n_concepts": 12, "n_rule": "core=涨停≥2家或最高≥3板；补到覆盖80%/上限12",
               "top_exact": {...}, "top_concept": {...}},
    "flow": {"t": "10:25:00", "source": "sector_flow.jsonl", "age_s": 300, "stale": false,
             "industry": {"in": [...], "out": [...]}, "concept": {"in": [...], "out": [...]}},
    "midday": {"t": "11:38:47", "source": "md/2026S4/2026-11-06.md", "quality": "live",
               "sections": {"午评": {"publish_time": "11:31:14", "len": 324, "headings": []},
                            "午间涨停分析": {"publish_time": "11:38:47", "len": 3981, "headings": ["光伏", "农业种植", ...]}},
               "brief": {"午评": "...", "午间涨停分析": "光伏 / 农业种植 / ..."}},
    "auction": {"002708": {"pct": -4.3, "d_after920": -0.82, "unm": -58800, "t": "09:25:00"}}
  },
  "memory": {
    "as_of": "2026-11-05T15:00:00", "available_at": "2026-11-06T00:39:19",
    "market": {"zt": 85, "rise": 4506, "avg": 2.41, "cycle": "高潮"},
    "context": {"context_id": "ctx:2026-11-05:002708", "dimensions": {...}},
    "rules": [...], "samples": [...], "prior_thread": {...}
  },
  "provenance": {"now.mood": {"path": "...", "mtime": "...", "rows_used": 1, "last_t": "09:41:01"},
                 "memory.market": {"path": "...", "available_at": "..."}},
  "missing": [], "stale": []
}
```

**实现硬点**：
- `now` 的源按“可用性规则”读取，不是按文件存在：
  - 追加日志（book_snap / index_snap / mood / signals / auction）：只取 `t <= as_of` 的行；跨日 `.gz` 也按行 t 过滤。
  - `kline_minute_live.jsonl`：只取 `barTime <= floor(as_of)`；文件不存在 → 由 `book_snap` 现合成，`quality="synth_from_book_snap"`，`missing += ["live_minute"]`，**不写成“1分钟线”**。
  - MySQL `kline_minute`：盘后才有；`available_at` 用 import 时间/`available_at.py` 的映射，盘中一律拒绝。
  - 日线 `kline_day`、`context_snapshot`、`topology`：用 `available_at <= as_of`；盘中日线缓存不可当收盘。
- `now.themes` 来自 mood 快照的涨停池（5 分钟粒度；09:33 看到的是 09:30 快照，必须显式写 t）；`now.flow` 来自东财行业/概念板块资金流（`sector_flow.jsonl`，5 分钟一次，板块内个股主力净额汇总，不等于个股主力）。**东财失败自动切新浪 MoneyFlow（净流入口径，不能和东财主力净额直接比）；单源日限200次、连续2次失败熔断30分钟。** 两者缺失时写 missing，不拿 T-1 顶替。
- `now.midday` = 午评 / 午间涨停分析，按 `cls_telegraph.publish_time` 做 as-of（11/06 11:31:14 / 11:38:47），不是 md 文件 mtime（否则晚间的 OCR 修正会让 10:30 读到 11:38 的内容）。01 放全文，02 只放摘要+主题标题。
- `memory` 不是“T-1 文件全塞”：只放决策需要的聚合（市况、五维、规则、相似样本、上一版 thread）；细节走按需查询。
- `snapshot_id` 写进 `pack.json`、`decision.lock`、viewer；回放只认 snapshot，不重读当天最新文件。

### 3.2 01 的信号：索引进包，明细按需

- `facts01` 新增两节：
  - `## 今日信号（本票）`：该票全部信号（002708 是 12 条；一般 < 30），每行 `t | sig | px | 一句话`；超过 30 条按类型聚合 + 只留最近 20 条。
  - `## 市场信号（聚合）`：按类型计数 + 每类最近 3 只票；**不放全量行**。
- `q.py` 新增命名查询：`signals <code|market> <D> [--since HH:MM] [--types S1,S7] [--limit N]`；只读 `results/_live/<D>/signals.jsonl`，按 `t <= at` 过滤。
- `decision_pack.retrieve` 的 required 增加 `signals`（本票）；`on_demand` 增加 `signals`（市场/其他票/指定类型）。这样 01 不会因为 969KB 的 signals 文件变大；模型想看什么自己查。
- 触发链里 `S7 09:40:51` 必须在 09:41 的 01 里；`S1 09:33:54` 必须在 09:35 的 01 里。用 11/06 回放断言。

### 3.3 分钟线：有主人、有健康、append-only

**有主人**
- `services/liveline/runtime/runtime.py::ensure()` 增加 `minute_live --run`，与 signals/push_bus 同级；`check_md --only mix` 只作为兜底，不再是唯一入口。
- `minute_live` 启动写 `scripts/temp/minute_live.heartbeat.json`：`{day, at, last_bar, last_write, bars, source, pid}`；每轮更新。
- `runtime` 健康检查：交易时段 `now - last_write > 90s` → 杀旧进程、重启、`results/health` 红、微信告警一次（不刷屏）。
- `alive()` 用 `psutil` 校验命令行包含 `minute_live.py`（同 runtime.py 的 `running()` 写法），并清理 stale pid。

**append-only**
- 现状：`write()` 每分钟 `build()` 全天 + 两个文件整体重写（tmp + `os.replace`），不是 append；好处是读者永远看到完整文件，坏处是每分钟重算、I/O 大、birth time 被刷新。
- 目标：只追加**已走完的分钟**，每行一个完整 JSON；启动/重启时读已有文件得到每个 symbol 的 last_bar，再从 `book_snap` 补缺失的分钟；`(symbol, barTime)` 去重；不重写历史 bar。
- 兼容：下游 `chain_steps.minute_bars`、`board_state`、`kline_reader`、`viewer` 都是“读全文件 → 建 dict”，append 不破坏；任何依赖“按 symbol 分组/文件顺序”的地方改成按 `barTime` 排序。
- 风险：如果某分钟被判定“已收盘”但 3 秒流还有迟到行，append 后不能改；用 `bar_end` 定义（label 已经是分钟结束）并在下一分钟才落盘，迟到行归下一分钟/丢弃，写 `gap` 标记。
- 回放：读 `kline_minute_live` 时按 `barTime <= as_of` 过滤；如果没有当时的文件，必须用 `book_snap` 合成并标 `quality`，不能读 15:02 的成品。
- `levels` 改：盘中优先读 `kline_minute_live`（as-of），MySQL 只在盘后/明确 `--source db` 时用；输出带 `source`。

### 3.4 决策线程与触发器（chain 的实际输出）

**线程**
- `results/_live/<day>/threads/<skill>_<code>.jsonl`（append-only），一行一次决策：
  ```json
  {"decision_id":"consult:...","thread_id":"liuyiqing:002708:2026-11-06",
   "planned_at":"...","scheduled_for":"09:40:00","triggered_at":"09:41:01",
   "world_at":"09:41:01","recorded_at":"09:45:30","available_at":"09:45:30",
   "snapshot_id":"sha1:...","prev_decision_id":null,
   "stance":"偏空防守","action":"...","orders":[...],"invalid_if":"...","next_check":"...",
   "delta":{...},"status":"ok"}
  ```
- `build_pack`：
  - `prev_decision` = `available_at <= at` 且 `world_at < at` 的最近一条；没有就是 `null`（第一次决策可以是空，用户说得对；空不是 bug）。
  - `since_prev` = 两次 snapshot 的**实际值**：价格路径、高低、量、均价、signal、mood、index；每项带 `t/source`；不是“0 根”。
  - 如果 `prev_decision` 的 `recorded_at > prev.world_at`，在 delta 里写 `decision_lag_s`，提醒模型“上一版是在世界已经走了一段之后才送达的”。
- `record_consult`：`decision_at = pack.at`（世界截止），`recorded_at/available_at = now`（送达）；`world_at = pack.at`；`prev_decision_id`；`snapshot_id`。决策账本 `decision` 表加 `recorded_at`（或 `delivered_at`）列，`_prev_decision` 按 `available_at` + `world_at` 查。

**触发器**
- `services/liveline/internal/thread_watch.py`（零 token）每 3 秒/1 分钟读同一个 `WorldSnapshot`，评估每条未结 thread 的 `invalid_if` / `next_check`：
  - 可机械判的条件：价格 `< / >`、相对决策价 `%`、跌破/站上均价、日高回落 `%`、signal 类型、时间到点。
  - 命中 → 写 `thread_event`（`invalidated` / `next_check_due`），微信推一条“09:41 计划已失效：现价 19.65，跌破均价 19.93，按 invalid_if”；**不自动交易**。
  - 同时把 thread 标 `overdue` / `invalidated`；如果 N 分钟内没有新决策，health 黄。
- 再决策（花 token，需批准）：命中 `invalid_if` 或 `next_check_due` 且该 thread 当日重判次数 < 上限时，排一条 `full_slow`，`prev_decision` + `since_prev` 就是上面线程里的；预算上限写配置（每 thread 每日 1~2 次，全局每日 N 次）。
- 固定时刻（09:35/09:45/10:30/14:30）只做**机械检查**，不默认花 token；只有 active thread 且条件满足才重判。这样“第二次真实调用”不是日程，是事件。

**“chain 没有实际输出”的根因与修法**
- 根因：预设=固定时刻一次性；`state.attempts` 防重复；没有 trigger bus；06 是 candidate，没人消费。
- 修法：thread 是输出本体（持久、可查、可回放）；trigger bus 保证该输出在条件变化时被更新；viewer/health 能显示“这条 thread 什么时候该有下一次、有没有按时发生”。

### 3.5 skill 沉淀：同一套 as-of

- `dimensions.build(day, code, at=None)`：
  - `market_stage(day, at)`：`mood.jsonl` 取 `t <= at` 的最后一条；没有 → `无数据`。
  - `position`：用 `at` 时刻的涨停/板高状态（3 秒/分钟/涨停池），不是收盘 mood 的 `up[2]`。
  - `mainline_role`：用 `at` 时刻的题材涨停家数。
  - `trend_pattern(code, day, at)`：日线只用 `< day` 的完整日线 + 当天 `minute` 到 `at`；不读盘中可能被写的当天日线。
- `samples_build.py`：
  - 每条样本增加 `situation`：`as_of = day + first_t`、`px/vwap/day_high_so_far/day_low_so_far/gap/pos/volume`、`mood at t`、`index at t`、`signals at t`、`board_state at t`、`theme phase`（T-1）、`provenance`、`quality`（`live` / `daily_only`）。
  - `today` 的全天 OHLC 移到 `outcome.day`；`next` 保留在 `outcome.next`；`outcome.available_at` 单独写；`situation` 里不出现结果。
  - 旧样本没有分钟/3 秒的，标 `quality="daily_only"`，只用于日线级规则；不参与盘中相似匹配。
- `similar.py`：按 as-of 五维匹配；返回 `same/diff + data_quality + time_distance`；outcome 只用于评分，不参与“当时可不可能知道”的判断。
- distill 硬约束加一条：**每条新规则必须挂一张 situation 卡（值 + t + source + quality）**；缺卡只能写“观察”，不能写规则。现有 11/2 的“个股+日期+五维+证据链”保留，但五维必须是 as-of 版本。
- 回填：先在 11/02~11/06 五天重建样本卡（零 token），对比旧卡看哪些票的 `position/cycle_stage` 从收盘标签变成盘中状态；再决定是否重跑更早的（有分钟数据的日期）。

---

## 4. 一次决策的完整数据流（目标态）

```
09:40:00 预设/事件触发
  → WorldSnapshot(as_of=09:41:01)
      now: index 09:41:00 / mood 09:41:01 / book 09:41:00 / minute last 09:40 / signals S1,S7
      memory: 11-05 close + context + rules + samples + prior thread
  → 01_facts: 本票信号索引 + 市场信号聚合 + 候选表（每行带 source/数据时间）
  → 02: memory 与 now 分节；冲突写差异
  → 03/04/06: 只能看 snapshot；额外查询走 ./q（signals/window/wminute/...）
  → 06: 决策 + invalid_if + next_check
  → record_consult: world_at=09:41:01 / recorded_at=09:45:30 / snapshot_id
  → thread 追加；push；注册 thread_watch
09:43:24 价格 19.65 跌破 19.93
  → thread_watch 命中 invalid_if → thread_event + 微信“上一版失效”
  → （可选，需预算）同一 skill 带 prev_decision+since_prev 重判 09:43 的世界
  → 新 thread 追加上一条的 delta；旧 thread 标 superseded
```

---

## 5. 防 live bug 的硬约束（lint + 健康 + 自测）

1. **as-of lint**（`engine/asof/lint.py`，零 token，每次 pack 构建时跑）：
   - 任何输入 `available_at > as_of` → 失败；
   - `minute` 的 `barTime > as_of` → 失败；
   - `signals` 行 `t > as_of` → 失败；
   - `prev_decision.available_at > as_of` → 视为 null；
   - `market_state` 同时出现 `memory` 与 `now` 且未标层 → 失败。
2. **数据质量标记**：`quality=live|synth|daily_only|missing`；synth 必须在 01 里显示“由 3 秒合成”，不能写“1分钟线”。
3. **健康**：分钟线 heartbeat > 90s、mood age > 6min、index age > 10s、signals 文件不存在、book age > 15s → health 红/黄；盘中不静默。
4. **订单校验**：`validate_orders` 必须以 `order.code` 解析每张单的昨收/涨跌停/持仓；多票 pack 里没写 `code` 的单直接拒绝（不能再把 600838 的单拿 002708 的涨跌停去校验）。11/06 已经出现这个 bug：600838/603955 的四张单被按 002708 的 G4 判错。
5. **失败不吞**：`minute_live.write`、`snapshot` 组装、`thread_watch` 评估的异常必须落 `errors.jsonl` + health；不允许 `except: pass` 静默。
6. **自测断言**（不是“没报错”）：
   - 11/06 09:35：`facts01` 现价 19.970、`minute.quality=synth`、`signals` 含 S1 09:33:54、`levels` 不再说“没有分钟线”、`market_state.memory.zt=85` 且 `now.mood.zt=11`。
   - 11/06 09:45：现价 19.84、`signals` 含 S7 09:40:51、`prev_decision=null`（因为 09:41 的决策 09:45:30 才 available，09:45:00 时不可见；09:46 可见）。
   - 09:46：`prev_decision` 能查到 09:41 决策；`since_prev` 有 09:41→09:46 的实际高低/量/信号，不是 0 根。
   - 故障注入：10:00 杀 minute_live，90s 内 runtime 拉起，health 红一次，pack 标 `missing` 而不是静默降级。
   - 沉淀：取 11/06 09:32 的样本，断言 `situation.day_high` 是 09:32 前最高，不是收盘 20.69；`outcome.day.close` 单独存在且 `available_at=15:00+`。
7. **回放口径**：回看页/重放只读 `snapshot_id` 对应的 world 文件和 pack，不读当天最新文件；如果 snapshot 缺失，明确写“不可回放”，不拿收盘数据补。

---

## 6. 迁移顺序（先零 token，后花 token）

| 阶段 | 内容 | token | 前置 |
|---|---|---|---|
| P0 | WorldSnapshot 服务 + 01/02/live02/levels 统一读它；minute_live 归 runtime + heartbeat/health + append；signals 查询 + 进 01；`validate_orders` 多票 code 修复；改标签（memory/now/synth） | 0 | 无 |
| P1 | thread + `record_consult` 时间修正 + `_prev_decision`/`since_prev` + thread_watch 机械失效提醒 + viewer 显示 thread | 0 | P0 |
| P2 | 事件触发再决策（invalid_if/next_check 命中 + 每日每 thread 限 1 次自动重跑 + 全局预算）；先 dry 回放 11/06，再实盘影子；每次 chain 都带连续 as-of / prev_decision / since_prev，结果推微信 | 花 token，需批准 | P1 |
| P3 | samples as-of 化 + distill situation 卡硬约束 + 重跑 11/02~11/06 样本对照 | 0（样本重建） | P0 |
| P4 | 一周 live 影子：只记录/推送，不自动交易；对比“旧包 vs 新包”在 5 个历史决策上的差异 | 0（回放） | P1+P3 |

**P2 的“第四件”不是固定 09:45 第二次调用**：固定调用只会得到“09:41 的想法 + 09:45 才送达”；事件触发才能得到“09:41 的想法 → 09:43 失效 → 09:43 重判”。先在 11/06 回放上验证（零 token 的机械失效 + 一次批准的重判），再实盘。

**P2 口径（11/7 用户定）**：
- 用户核心用法 = 预设 skill 时间点看某只票/给买入建议 → chain 跑完推微信 → 失效 → 再跑 chain 再推 → 用户盘中追问 → 再跑；**每一次 chain 都带连续的 as-of 实况条件**（不是重放旧包）。
- 参考 paperline 的“触发动态 + 冻结”：同一 thread 正在跑时**冻结**新的自动触发，只留一档 pending；结果回来后再 re-arm，避免同一票叠跑/抢 token。
- 自动重跑上限暂定 **1 次/票/日**（因为还不知道现有沉淀下 chain 的时效频率）；用户手动追问不占这个上限。全局每日自动重跑另设上限（默认 10）。
- 触发源：P1 的 `invalid_if` 命中才自动重跑；`next_check` 到点只推机械提醒，不消耗 1 次/票/日。命中先推 P1 机械失效提醒（零 token），再按上限决定是否花 token 重跑。重跑结果推微信；没预算就只保留机械提醒。
- 每一次重跑都必须带 `prev_decision + since_prev + snapshot_id`；如果上一版送达时世界已经走了一段，写 `decision_lag_s`，不能假装是当刻想法。
- **实现（11/7）**：`recall.py` 消费 `thread_watch` 的失效事件；`run_pending` 调 `full_slow`（at=当前时刻），结果推微信并写 thread/ledger；`runtime.ensure` 拉起 recall worker；开关 `THREAD_RECALL`。自测 `scripts/test/recall_test.py` 用假链验证冻结/上限/消费，不花 token。

---

## 7. 不自信点

- 11/06 当天 minute_live 具体是“没拉起/拉起后崩/锁误判”中的哪一个，现有证据无法区分；必须先补心跳和启动日志，不能事后编原因。
- `kline_minute_live` 的 append 改造对下游的影响，我只静态检查了 `chain_steps/board_state/kline_reader/viewer` 四个消费者；还有没有其他按“symbol 分组”假设的读者，需要全局 grep + 跑一遍自测确认。
- `mood` 是 5 分钟粒度，做不到 3 秒级“同一时刻”；设计目标是“同 as_of + 每个源标自己的 t/age”，不是“所有源同一秒”。
- as-of 样本只能覆盖有分钟/3 秒数据的日期（约 10/09 起）；更早的样本只能 `daily_only`，不能假装有盘中情境。
- P2 的 token 成本取决于每天触发次数；建议先设“每 thread 每日 1 次、全局每日 10 次”的硬上限，跑一周看命中率和收益，再调。
- `WorldSnapshot` 如果每次全量扫 `book_snap` 会慢；实现时要增量/缓存（按文件 offset + 行 t），但缓存不能破坏 as-of，需要单测。

---

## 8. 与现有架构的关系

- 这不是推翻 11/7 的 `api/services/engine`，而是给它补上“时间/来源/线程”三条线：
  - `engine/query/world.py` = 唯一世界快照；
  - `engine/asof/lint.py` = 硬约束；
  - `services/liveline/internal/thread_watch.py` = 触发器；
  - `services/market/internal/minute_live.py` = 有主人的 live 分钟线；
  - `ontology/ledger.py` = 决策/事实的 as-of 账本（补 `recorded_at`、`snapshot_id`、`prev_decision_id`）；
  - `services/mentor/internal/samples_build.py` + `dimensions.py` = 沉淀的 as-of 卡。
- 旧的 paper/chain 回放只读；不影响。
