# TODO · 只放未完成

> 完成即删，过程进 `docs/archive/`（本轮全量备份：`docs/archive/TODO_20261108_full.md`）。
> 每天重启先读「📋 我可顺序做」；用户可随时改本文件，修改前重读现版，只改自己的部分。
> 标签：📋 我可顺序做 · ❓ 等你拍板 · 👤 你手动 · ⏳ 在跑 / 定时。

## 📋 我可顺序做

### A. 马上可做（不等数据）

（无。分钟线补数已完成 517 只；深V统计 7,232 样本，先低后高 37%，低点 09:32 / 高点 10:50/ 最高 +5.04%；报告 `docs/review/path_analysis_20261108.md`。）

### B. 等数据 / 等时间（标好条件）

3. **S3 补充样本**（11/09 后）：当前 125 条。
4. **11/09 开盘前 signal 上线**（11/09 08:30 前）：重启 runtime + 四项验收（推送行、S21 阈值、water/stock_type 字段、a/b/c 对比）。
5. **11/09 live 验收**（盘中）：runtime 拉起 minute_live / thread_watch / recall；失效提醒只推一次；sector_flow 备源；03/04/06 partial；用 11/06 的 09:35/09:45/09:50/10:00 对照。
6. **11/09 S4a 盘中验收**（盘中）：真实推送是否按 role/ 板高分桶、n≥20；`S4a·a买入` / `S4a·a卖出` 是否按持仓分开。
7. **样本外 11/09~11/11**（新样本）：验证 S11 / S4b / S8 / S7 / S4a 的 `a买入` 组。
8. **S2 涨停档扩样本**（等 60 天信号）：当前纯 10 cm n=8，已确认正期望（高胜 75%、P25 +2.94%）。
9. **regime 动态化**（等 60 天信号 + 完整 ctx）：11/8 快速消融不可靠。
10. **intraday_path 回放验证**（等 11/09 盘中数据）：影子已接，只记录不判决。
11. **一日游续二板**（暂不立项）：等样本 / 数据齐再开。
12. **订单 prompt 对照**（等真实挂单）：下一批真实挂单看尾盘封死 / 引力传媒断板 / 上海九百 0.75%。
13. **hermes 图片队列**（等下个交易日）：验证 "新图+文字并发"。
14. **自选常态化**（今晚计划已给，待落地）：在 check md 链末尾加「生成 T 日自选计划」，或新增触发词 `自选计划`；T-1 日晚推，含理由 / 操作 / 失效条件。

## ❓ 等你拍板（我不先动）

## 👤 要你手动做

- git add/commit/push 由你亲手做。
- 重新编译 application（`ProcessUtils.venvPython` 改 `.venv` 优先）。
- 11/09 08:05 看发哥提醒；09:00 看 `scripts/temp/premarket_focus.log` 兜底。
- `ClaudeCliRelay` ACL 只允许 Administrators 写。
- 每天 2~3 张关键 K 线：竞价跌停被抢、跌停开急拉二封 / 未二封、标准烂板回封 / 烂板、妖债正股涨跌停日、优质做 T 日。
- 1 板- 断-1 板名单继续只看，不自动进池。
- 手机自选整理 / 扩到 50；执行后发截图，我同步 `watchlist_user.json`。
- 主题面板联测：看 `results/_live/<日>/theme_board.html` 的 PC/ 手机排版。
- 11/6 数据七项 A~G 的 C 项核销（A/B/D/E/F/G 已完成，见 `docs/review/data_map_ag_audit_20261107.md`）。

## ⏳ 在跑 / 定时

- 每交易日 07:58 换会话；换前 drain_pending 扫未答 / 未推项。
- `InvestmentToolLiveV2Planned` 每分钟检查预设；runtime 同时兜底 minute_live/thread_watch/recall。
- 09:00 聚焦卡：Hermes cron × Windows 兜底；盘前采集、LiveWatch, PanelCollect 按计划任务运行。
- 每晚 check md：机械采集、导师逐笔、预测核销、signal_odds、种子池 / 预案、viewer；花 token 步骤不得未经批准批量补跑。
- `daily_health.py` 继续看 req_guard/tdx_guard 熔断、日计数和数据新鲜度。
