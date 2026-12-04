# 迁移后沉淀路径排查（2026-11-23）

> 触发：B站桃哥管线 11/06 后停更；用户要求“逐一排查其他沉淀是否也被路径迁移影响”。
> 方法：① Python `__file__`/`SCRIPT_DIR` 相对路径全扫；② Java 引用脚本路径全量比对存在性；③ 计划任务 Action 路径全量比对；④ 健康报告/今晚 check md 回执；⑤ `api/cli.py list` 导入自检。不跳步、不凭印象。

## A. 已确认并修复（6 处）

| # | 文件 | 问题 | 修复 | 证据 |
|---|---|---|---|---|
| 1 | `scripts/services/document/bilibili/process_video.py` | `ASSETS = SCRIPT_DIR.parent/"models"` 指向不存在的 `services/document/models`，`correct` 阶段缺 `stock_dict.json` | 优先 `scripts/models`，旧路径兜底 | 11/23 桃哥全链通过（txt/vision/pages） |
| 2 | `inv-stock/.../bilibili/service/impl/BilibiliVideoServiceImpl.java` | `runNode("bilibili/fetch_bilibili.mjs")` / `runPython("bilibili/process_video.py")` 按 `scripts/bilibili/...` 找，实际在 `scripts/services/document/bilibili/...` → 11/09 起下载/处理失败（空目录） | 3 处改为 `services/document/bilibili/...` | grep 旧路径残留 0；用户 19:35 已重启 inv-stock |
| 3 | `process_video.py:1523` | 清理旧帧 `root = SCRIPT_DIR.parent/"results"/"bilibili"` 指到 `services/document/results` | 改 `SCRIPT_DIR.parents[3]/"results"/"bilibili"` | py_compile |
| 4 | `process_video.py:1355-1357` + `asr_correct_local.py:12` | `local_llm`/`asr_correct_local` import 路径依赖旧 ASSETS；asr BASE 少上溯一级（到 services 而非 scripts） | 改 `ASSETS` / `SCRIPT_DIR`；BASE 上溯 4 级 | py_compile |
| 5 | `scripts/services/document/bilibili_backfill/backfill_bilibili.py` | `SCRIPTS` 指向 `document`、`FETCH_JS`/`PROCESS_PY` 仍 `scripts/bilibili`、`VENV_PY` 指向 root/.venv | `SCRIPTS=parents[2]`、FETCH/PROCESS=`scripts/services/document/bilibili`、VENV=`scripts/.venv` | 待桃哥 LLM 段实跑验证 |
| 6 | `skills/taoge-skill/workflows/sum.md` | 引用不存在的 `scripts/backfill_taoge/backfill_taoge.py` | 改 `scripts/services/document/bilibili_backfill/backfill_bilibili.py` | 双副本已改 |


## B. 假阳性 / 无需修

- `youzi.js`、`tzzb_ledgers.js`：grep 子串命中 `.json`；Java 实际读 `youzi.json`/`tzzb_ledgers.json`，文件存在且在用（LHB/tzzb 健康绿）。
- Python `ROOT = Path(__file__).resolve().parents[4]` 逐个核过：`rule_time_state`、`annotate_shot`、`board_state`、`opponent_model`、`regime_state`、`temp_ttl` 均正确；`planned_dialogues.json`、`viewer_tpl.html` 存在。
- 计划任务 14 个 Action VBS 全部存在（ClaudeSessionRollover / FageRemind / LiveWatch / PanelCollect / PremarketFocus / LiveV2Planned / LiveV2Runtime / TempTTL / RuleReviewPush / Hermes×3 / CliRelay / PaperLineFleet）。
- `scripts/api/cli.py list` 28 工具正常导入。

## C. 逐链状态

| 链 | 入口 | 状态 | 证据 |
|---|---|---|---|
| B站 3 UP | `fetch_bilibili.mjs` → `process_video.py` → sum/distill | **断（11/09 起空目录）**；根因 A1+A2 已修 | 空目录、健康黄、今日手动通过 |
| tzzb 六 ledger+ | `fetch_tzzb.mjs` / `tzzb_ledgers.json` | 绿 | 健康 11/23 全部最新 |
| CLS | `cls_image_ocr.py` / `fill_cls_md.py` | 绿 | 早报/收评 11/23 |
| 龙虎榜 | `youzi.json` | 绿 | 最新 11/23 |
| 发哥 | `fetch_wechat.mjs` / `forecast.json` | 绿 | 今日 spec/forecast/remount |
| market/kline | `kline_inbox.py` / `nightly_recalc.py` | 绿 | nightly 11/20 steps ok |
| paperline/liveline | `viewer.py` / runtime | 绿 | 今日 viewer 19:25 |
| 计划任务 | 14 VBS | 绿 | 全部存在 |

## D. 未闭环 / 待观察

- **B站 11/09~11/20 补跑**：空目录=从未下载/ASR；需全链路补（不是重跑 ASR）。顺序见 TODO C；等用户发令。
- **桃哥 11/23 DB 状态**：`markSummarized` 跳过 1（非 VISION_DONE）；手动处理未走 Java 状态机；Java 重启后由 handler 推进或补状态，不影响 md。
- **财联社涨停池 11/23 红**：ztpool 步待夜间 check md；非路径迁移。
- **health 黄**：tzzb 停更/未更新（已知）；`em_clist` 93 UNAVAILABLE（源问题）；sina 7634/8000（预算）——均非路径迁移。
