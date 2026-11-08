# scripts 架构约定 v1（2026-11-07 用户令：先改架构思维，再动代码）

> **11/7 已落地的新架构层见 `scripts/README.md`**：`api/ services/ engine/ ontology/ utils/ config/`；本文保留分层原则与搬家决策，目录状态以 README 为准。

> 现状：Java（Spring Boot）已有 163 个类、10 个 domain 包；Java **实际调用 10 个脚本**（另有 2 处注释/报错文案里的旧路径 `scripts/fetch_tzzb.mjs`、`scripts/fill_cls_md.py`，不是真实调用）。
> 活跃脚本 485 个（426 py + 59 mjs，不含 venv/temp/archive；2026-11-07 已删 `lhb/import_lhb_db.py`），其中 65 个依赖 pandas/绘图/ASR/VLM 等重库。
> 分层盘点（v0 启发式）：worker 178 / service 162 / legacy 102 / infra 23 / entry 21。
> 问题不是“脚本多”，是**没有稳定的层和依赖方向**：service 直接读文件、domain 互相 import、temp 被当模块用。

## 1. 五层模型（和 Spring 的 controller/service/repository 对齐）

| 层 | 职责 | 归属 | 例子 |
|---|---|---|---|
| **L0 Interface / Entry** | 定时任务、HTTP、CLI 入口；只做参数/校验/调用，不写业务 | Java Quartz / 薄 py 入口 | `MarketDailyHandler`、`check_md_daily.py`、`live/v2/runtime.py` |
| **L1 Application / Orchestrator** | 一次任务的步骤编排、状态机、失败重试、留痕 | Java 优先；Python 可保留 | `nightly_recalc`、`check_md`、`mentor_consult` 的 02→03→04→06 |
| **L2 Domain Service** | 可复用的业务规则/计算：信号、路由、样本、预测、复盘 | Python（少量 Java） | `signals.py`、`theme_tree.py`、`samples_build.py`、`forecast_ledger` |
| **L3 Adapter / Repository** | MySQL、文件、HTTP、行情源；只做读写，不做判断 | Java（DB）/ Python / Node | `fetch_tzzb.mjs`、`collect_daily.mjs`、`store.py`、`manual_backfill.py` |
| **L4 Worker / AI** | 重计算/模型：ASR、VLM、OCR、本地 LLM、K 线绘图、回测 | Python 专用，绝不进 Java | `process_video.py`、`cls_image_ocr.py`、`kline_study/*` |
| **L5 Tool / Legacy / Temp** | 一次性工具、旧 paper/chain、临时实验 | 归档/删除 | `paperline/vendor/`、`chain/run_chain.py`、`test/`、`temp/`；**`chain/chain_steps.py` 是活跃共享库，不归 L5** |

## 2. 依赖规则（lint 检查，不靠自觉）

1. L0 → L1 → L2 → L3；**L2 可以调 L4，但只能通过 CLI/HTTP 契约**，不能 import worker 内部。
2. **L2 不许 import L0**（domain 不能调 orchestrator/entrypoint）。
3. **L3 不许 import L2**（adapter 不能反向依赖业务）。
4. **L5 只能被人工执行，任何 L0~L4 不许 import L5**（尤其 `scripts/temp`）。
5. 跨 domain 只走对方 `service` 的公开函数；不许直接读对方私有文件格式。
6. 所有入口必须接受 `--date` / `--dry` / `--json`（或等价参数）；输出末行可解析。

## 3. Java / Python / Node 边界

- **Java（Spring Boot）= 系统记录 + 调度 + 事务 + 状态机 + 账户/撮合 + 推送**：行情入库、tzzb 同步、B 站状态机、paper 账本、Quartz、reconcile。
- **Python = 决策与数据科学**：信号、路由、样本、本体、预测、回测、ASR/VLM/OCR/LLM。
- **Node = 抓取**：需要 JS/反爬/页面渲染的源（B 站、东财、同花顺、财联社）。
- **契约**：Java 调 Worker 用 `python xxx.py --json` / `node xxx.mjs --json`，返回 `{ok, data, error, trace_id}`；退出码 0/1/2；幂等键写入参数。
- **迁移原则**：只把 **纯编排/DB/文件** 的 L1/L3 往 Java 搬；带模型、pandas、图像、ASR 的 L4 **不搬**，把它包成稳定的 worker。

### 现在 Java 实际调用的脚本（唯一需要正式契约的面）

`market/index_constituents.py`、`market/backfill_history.py`、`health/reconcile_push.py`、`lib/gpu_lock.py`、`md/nightly_recalc.py`、`md/format-markdown.mjs`、`kline_study/kline_inbox.py`、`cls/cls_image_ocr.py`、`dfcf/paper/daily_digest.mjs`。

**2026-11-07 复核后的搬家决定（用户确认）**：

| 脚本 | 结论 |
|---|---|
| `lhb/import_lhb_db.py` | **已删**：Java `LhbImportServiceImpl.importAll/importRecent/importDay` 已覆盖历史+每日入库（含 18:00 完整性、is_primary、seat_rank、youzi） |
| `health/reconcile_push.py` | **搬逻辑**：ITEM 映射 + 排版进 Java；发送仍走 `wx_send.py`（统一微信出口，带配额/去重/outbox，不能绕过） |
| `market/index_constituents.py` | **暂不搬**：build 是纯数据处理（留 Python）；import 写 MySQL 但增量/冻结/软删逻辑复杂、且是这三张表的唯一写者 → 作为**显式 Python DB-writer 例外**，等这些表需要 Java 侧写入时再拆 |
| `market/backfill_history.py` | **不搬**：一次性历史回补工具，跑完归档 |
| `lib/gpu_lock.py` | **不搬**：跨语言共享锁文件协议，Java/Python 都要读 |
| `md/format-markdown.mjs` | **不搬**：用户 11/7 定保留 Node worker（Prettier） |
| `md/nightly_recalc.py` | 编排壳：可改 Quartz 调 worker，但不是“搬进 Java”的纯逻辑 |
| `kline_inbox.py` / `cls_image_ocr.py` | worker（图像/OCR），留 Python |
| `daily_digest.mjs` | 旧 paper 线；paper v1/v2 退役后一起归档 |

**结论：不是 485 个脚本都能/都该进 Spring Boot；这次真正动的只有 1 个删（已做）+ 1 个搬逻辑（reconcile_push），其余保持 worker/tool。**

## 4. 目录与命名（渐进，不一次性搬家）

- 现阶段保留按域目录（market/live/knowledge/...），但每个域内部按层拆：
  ```
  scripts/<domain>/
    entry/      # L0 入口（薄）
    service/    # L2 业务
    repo/       # L3 本域适配
    worker/     # L4（仅需要时）
    legacy/     # L5（只读归档）
  ```
- 文件命名：入口 `run_*.py` / `collect_*.py`；服务 `*_service.py`；适配 `*_repo.py`；worker `*_worker.py`。
- `scripts/utils/lib` 只放跨域基础设施（DB/日志/HTTP/配置），**不放业务**。
- 任何脚本顶部写 5 行：用途 / 层 / 输入 / 输出 / 被谁调用。

## 5. temp 政策（2026-11-07 已执行）

- `scripts/temp` 是**非持久区**，不进 git、不许被 import。
- 唯一保留的运行时输入：`collect_book_extra.txt`（3 秒盘口/竞价/种子的自动块）。
- TTL：日志 7 天、备份 30 天；`*.bak_*`、`*_bak_*`、`*_before_*` 一律视为可清理。
- 2026-11-07 已把 1,482 项 / 1.2G 移到 `C:\Users\admin\dev\_archive\investment-tool-20261107\temp\`，仓内 temp 从 1.2G 降到 652K。
- 后续：把 `collect_book_extra.txt` 移到 `scripts/services/liveline/internal/config/`（或 `data/`），temp 只留空目录。

## 6. 日志 / as-of（下一步）

- 统一事件日志：`ts, trace_id, layer, action, as_of, available_at, source_id, version, ok, error, cost`。
- 所有 repository 读数据必须显式传 `as_of`；回看 = 把 as_of 设到过去（遮住未来）。
- 所有 worker 返回 `trace_id`，Java/编排器把它写进调用日志，能还原“哪次决策用了哪版数据”。

## 7. 迁移顺序（先薄后厚）

1. **冻结活路径**：列出 Quartz/CLI/盘中入口，其余标 legacy；先不删代码，只加标记。
2. **契约化 Java 实际调用的脚本**：统一 `--json` + 退出码 + trace_id；Java 侧加一层 `ScriptWorkerClient`。
3. **这次只搬 1 个**：`reconcile_push` 的 ITEM/排版逻辑进 Java，发送保留 `wx_send.py` 出口；`import_lhb_db` 已删（Java importAll 覆盖）。
4. **暂不搬**：index_constituents（build/import 留 Python，显式 DB-writer 例外）、backfill_history（一次性工具）、gpu_lock（跨语言锁）、format-markdown（用户定留 Node）。
5. **抽 L2 service**：从 live/knowledge/mentor 里把纯函数抽出来，入口只做参数；先抽 signals/theme_tree/samples/forecast。
5. **语义层 DB**：entity/edge/as-of（另文）；repository 统一走它。
6. **路由**：regime key → skill 选择；不辩论，选风格后跑该 skill 的现有链。

## 8. 判断一个脚本该去哪（一问四连）

1. 它被谁调用？（Quartz / Java / CLI / 人工）
2. 它读什么写什么？（DB / 文件 / HTTP / 模型）
3. 它有没有重库/模型？（有 → Python worker）
4. 它是不是一次性/旧模式？（是 → legacy/temp，归档）

四项答完，层和语言基本就定了；不需要按文件数拍脑袋。
