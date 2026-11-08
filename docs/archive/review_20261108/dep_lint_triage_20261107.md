# 依赖 lint 61 条 triage（2026-11-07）

> `dep_lint.py` v0 首跑 61 条；逐条看后分三类。v0 的层判断是启发式，不能当架构裁决。

## 1. 误报：函数内惰性 import（不当加载期越层）
- `paperline/q.py` → `world_snapshot`（函数内）
- `utils/lib/forecast_sources.py` → `viewer` / `viewer_extra` / `replay_report`（函数内）
- `signals.py` 的 `manual_backfill` / `world_snapshot` / `driver` / `radar`（函数内或运行时）
- 这些不会在模块加载时把 L0 拖进 L2/L3；lint 已改为只看模块级 import。

## 2. 共享底座/公开查询（设计允许，不直接改）
- `manual_backfill`：通用 MySQL 连接（很多服务用它连库）；应后续抽成 `utils/lib/db.py`，但不是今天的安全小改。
- `kline_db`：行情库只读连接。
- `open_bins`：13 档定义，规则/体检/信号共用。
- `pack` / `world_snapshot`：paperline/liveline 公开只读入口。
- 这些已加入 lint 的 `SHARED` 白名单，单列不判违规；真正的“共享底座抽离”是长期重构，另行排期。

## 3. 已修的安全真违规（不动行为）
- `scripts/ontology/__init__.py`：顶层 `from engine.runner import run` → `query()` 内惰性导入。
- `scripts/ontology/backfill_chain.py`：顶层 `import manual_backfill as mb` → `main()` 内导入。
- 两者只改导入时机，不改参数/返回/数据。

## 结果
- 重构后：扫描 362 个活跃 py，**模块级分层/违禁 0 条**；unresolved 2,699 条（多为 sys.path 本地模块名，不是违规）。
- 结论：当前没有“模块加载期低层拖高层”的真违规；共享 helper 抽离是长期工程，不为了 lint 分数改业务。
- 不自信点：v0 只看模块级 import、`SHARED` 白名单可能遮住真实耦合；语义层 entity/edge/as-of 的统一还没做。
