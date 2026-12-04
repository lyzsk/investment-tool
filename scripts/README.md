# scripts/ 架构说明（2026-11-07）

> 目标：**业务能力 → 技术能力**，高内聚低耦合；模型只读 `api/tools.yaml`，不扫 485 个脚本。
> 旧操作手册：`scripts/README_ops.md`；给人看的架构/研究材料：`docs/research/architecture/`。模型只读本 README + `.claude/CLAUDE.md` + `docs/TODO.md`。

## 1. 顶层结构

```
scripts/
  api/                  # 模型/CLI 唯一入口 + 工具清单
    tools.yaml          # 工具名/参数/返回/as_of/超时
    cli.py              # list / call；模型只读这里
  config/               # 共享配置：liveline_consult.json / liveline_harness.yaml / liveline_linkage_window.json；动态采集名单 collect_book_extra.txt 单列，不当配置
  engine/               # 跨业务域可复用框架（怎么跑）
    collect/            # job spec（dataset/mode/scope/source/sink）
    runner.py           # 统一 worker 调用（venv python/node、超时、trace_id）
    query/asof.py       # as-of 可见性
    decide/route.py     # regime→skill 路由 v0（不做跨风格辩论）
    review/score.py     # 预测核销/记分卡
  ontology/             # 语义层门面：entity/edge/as-of/血缘（底层逐步搬入）
  services/             # 业务域（高内聚），内部再分技术能力
    market/{internal,quotes,holders,rotation}
    lhb/internal
    mentor/{internal,tzzb,skills_ver}
    document/{cls,bilibili,bilibili_backfill,wechat,md}
    liveline/{internal,runtime}   # 唯一 live 线（原 v2 已并入 runtime）
    trade/dfcf
    theme/                 # 主题面板/产业树门面（实现仍在 ontology/knowledge）
    review/internal
    kline/internal
  ontology/             # 语义层：knowledge（题材/情境）+ core（事件本体）+ 门面 + ledger
  engine/               # runner/collect/query/decide/review + review/health
  utils/                # lib/hermes/llm + paths/notify + sync_skills
  paperline/            # 唯一 paper 线（含 chain.py 入口；vendor 复用旧撮合/账本）
  tools/                # 研究/架构图/一次性工具
  test/                 # 活跃探针（telegraph/board 等，nightly 仍调用）
  chain/                # common.py=两线共享只读事实/人格/分钟线；chain_steps.py=旧兼容入口；run_chain.py=旧链驱动器
  dfcf/snapshots/       # 实盘隐私区（固定路径，不搬）
  config/ temp/ models/ .venv/  # 配置/临时/模型/环境
```

## 2. 调用层级

```
Java Handler / Quartz / Cron / Claude / CLI
        ↓
api/tools.yaml + api/cli.py
        ↓
services/<业务域>/<能力>
        ↓
engine/runner.py → 旧脚本 / 新 worker
        ↓
ontology / utils / config / 数据底座
```

- **api**：只做参数校验、工具路由、返回统一 `{ok, trace_id, exit, stdout, stderr}`；不写业务。
- **services**：业务域；跨域只走对方公开函数，不 import 对方内部。
- **engine**：可复用框架；不 import services（业务通过参数/回调注入）。
- **ontology**：语义/时间/来源；所有查询必须带 `as_of`。
- **workers**：只通过 CLI/HTTP 契约调用，不被 import。
- **legacy/tools**：不被任何层 import；`chain/chain_steps.py` 是**活跃共享库**，不是 legacy。`run_chain.py` 与已删除的 `chain/_archive/` 才属于旧链/历史。
- **跨域调用允许**：可以复用其他域的公开函数/只读 CLI；不得读私有状态、写对方账本或绕过 as-of/权限约束。公共函数见本文件“当前活跃公共契约”。

## 3. 模型怎么用

```bash
python scripts/api/cli.py list
python scripts/api/cli.py call market.compute '{"feature":"regime"}'
python scripts/api/cli.py call document.backfill_status '{}'
python scripts/api/cli.py call liveline.decide '{"kind":"focus","date":"2026-11-09"}'
```

每个工具在 `api/tools.yaml` 有 `description / when_to_use / input / output / as_of / timeout_s`。
模型发现工具只读这份清单，或调用 `cli.py list --json`。

## 4. 当前迁移状态（重要）

| 项 | 状态 |
|---|---|
| 新架构层（api/services/engine/ontology/utils/config） | **已落地**，`api/cli.py` 可调用 28 个工具 |
| B 站历史补跑 `backfill_bilibili` | **已物理搬到** `services/document/bilibili_backfill/`，state/index/logs 随迁；Java 3 处路径已改 |
| 活跃实现（market/lhb/mentor/cls/bilibili/wechat/md/knowledge/ontology/live/hermes/dfcf/kline_study/quotes/health/lib/review/skills_ver/holders/rotation/research/claude_profile） | **已物理搬入** `services/*/internal`、`ontology/*`、`utils/*`、`engine/review/health`、`tools/research`；旧路径留兼容 wrapper（Java/计划任务仍可跑） |
| 旧 `paper_v1/v2` | **已删除**；唯一 paper 线 = `scripts/paperline/`（含 vendor 复用模块）；`test/` 因 nightly 仍调用，保留在 `scripts/test/` |
| `dfcf` | 代码进 `services/trade/dfcf`；`dfcf/snapshots/` 隐私区固定在原路径 |
| `collect_book_extra.txt` | **已从 temp 移到** `config/` |
| `paperline`、`liveline` | **唯一两线**；旧 `paper_v1/v2` 已删除、live v2 已改名 runtime，不再有版本目录 |
| `temp/` | 只允许日志/锁；运行时输入已移出；禁止 import |

> 迁移完成：Java 源码与 Windows 计划任务均已指向新路径；旧 `paper_v1/v2` 删除；`live/v2` 并入 `services/liveline/runtime`；不再保留版本目录。已跑 `py_compile`、`api/cli.py`、`premarket_focus --dry`、`check_md --only lhb --dry`、`mentors --selftest`。

## 5. 新增能力的做法

1. 在 `services/<域>/` 加函数（只做参数→调用，不写长逻辑）。
2. 在 `api/tools.yaml` 加工具（名称/描述/参数/返回/as_of/超时）。
3. 在 `services/registry.py` 注册。
4. 若需要新引擎能力，先加 `engine/*` 接口，不要在 service 里写调度/限频。
5. 自测：`python scripts/api/cli.py call <tool> '<json>'`。

## 6. 当前活跃公共契约（不是“跨域一律禁止”）

- `chain/chain_steps.py`：01 事实、人格、名称、as-of 分钟线的共享实现；liveline 与 paperline 都可调用。
- `paperline/pack.py`：只公开 `real_start` / `mentor_pos_pct` / `skill_text` 等已被实际使用的只读函数。
- `paperline/q.py`：公共只读查询 CLI；模型经 `./q` 调用，不得写业务库/下单。
- `services/liveline/runtime/world_snapshot.py`：跨域只读世界快照；`persist=False` 或 `WORLD_SNAPSHOT_PERSIST=0` 时回放不写正式 `_live`。
- `services/market/internal/market_knowledge.py`：market-skill 统一语义层（M/KD/KS/U → `results/_live/market_knowledge.jsonl`，带 tags/status/evidence/source）；信号、蒸馏、自选卡、聚焦共用 `match/brief`。
- `services/liveline/internal/kline_similar_daily.py`：K 线相似度日更（候选池分钟路径 + 当日四桶预计算）；盘中由 `runtime.py` 在 10:00/10:30/11:30/14:00 前预计算。
- `utils/lib/req_guard.py/.mjs`：HTTP 外网统一限速/预算/熔断；`utils/lib/tdx_guard.py`：通达信 TCP 同等防护。

字段、输入输出、允许调用方和修改规则以本文件、函数签名、harness/schema 和契约测试为准。

## 7. 不变的红线

- 不把指标/因子当采集：采集只保存原始观测，指标走 Compute。
- 不做跨风格多空辩论：路由选中风格后跑该 skill 的 02→03→04→06。
- 不把业务写进 api/utils/config；不 import temp/legacy。
- 未批准不批量花 token；机械步骤零 token 先行。
