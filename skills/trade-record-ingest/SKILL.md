---
name: trade-record-ingest
description: "Use when 用户贴交割单/成交记录/成交截图（含成交时间/证券买入/卖出/委托时间）→ 项目级固定链：落盘 snapshots→reconcile→paper viewer→统一 replay_viewer→验证。项目工作流 skill，不是 tzzb 人格/账本 skill。"
---

# trade-record-ingest · 交割单 → 回看页固定链（项目工作流，2026-11-23 建）

## 为什么存在
用户每天贴实盘交割单；**聊天文本不会自动落盘**。漏落下盘 = viewer 0 成交/旧页（11/19、11/23 两次）。本 skill 把这条链固定成项目级流程，CLI 重启后仍能按触发词执行。

## 触发
用户消息含：交割单 / 成交记录 / 成交截图 / 成交时间 / 证券买入 / 证券卖出 / 委托时间，或说“今天的交易记录 / 我的成交”。
**收到即做，先于任何其他任务**（不要先跑研究、复盘、审计、B 站管线）。

## 固定链（零 token）
1. **落盘**：从贴的文本里取 **成交区**（表头含“成交时间 / 成交数量 / 成交价格”），写到
   `scripts/dfcf/snapshots/<YYYY-MM-DD>_成交_交割单.txt`（UTF-8；只放成交区；204001 逆回购可留，解析器会排除）。
   - 日期取成交行/导出时间；跨日记录按成交日拆文件。
   - 若只给“委托区”（含 已成/已撤/委托价格），先要成交区；委托行会被 `已成` 打断，解析器不认。
2. `scripts/.venv/Scripts/python.exe -X utf8 scripts/services/trade/dfcf/reconcile_fills.py --date <D>`
   → `results/review/reconcile_<D>.md`（成交 N 笔 / 配对盈亏）。
3. `... scripts/paperline/viewer.py --date <D>` → `results/inv-stock/paperline/viewer_<D>.html`（“你的成交 N”）。
4. `... scripts/ontology/knowledge/replay_viewer.py --date <D>` → `docs/private/replay_viewer.html`
   （**统一入口，5 天可切换；用户看这个**）；按日备份 `docs/private/replay_viewer_<YYYYMMDD>_live.html`。
5. **验证（缺一不算完成）**：
   - 用 `scripts/utils/lib/broker_trades.py` 解析落盘文件，断言 成交笔数 >0（2026-11-23 实测 5 笔）；
   - `results/review/reconcile_<D>.md` 存在且含股票名；
   - paper viewer 的“你的成交 N” >0；
   - 统一页 mtime 在 2 分钟内、大小 >1MB、`grep 股票名` >0；
   - 回复用户统一页路径 + 让 Ctrl+F5；附 reconcile 的百分比（数量/金额只留在 snapshots/docs/private，不写 md/git）。

## 触发/重出逻辑（回答“为什么没自动更新”）
- `check_md_daily.py` 的 viewer 步（约 1862-1888 行）：snapshots / consult / tzzb state 比页面新时重出；
- `scripts/dfcf/snapshots/order-skill/real_log.py` 的 `refresh_viewer(D)`（11/19 用户批 A）：保存成交后重出；
- **两者都只在成交文件存在且更新后触发**；没有聊天监听，所以第 1 步是唯一人工入口。

## 失败处理
- `reconcile_fills` 0 笔：检查是否只贴了委托区 / 方向写法 / 日期；解析器容错 `证券买入/买入/买`、`证券卖出/卖出/卖`，排除 已撤/废单/204001。
- viewer 失败：抓 stderr；检查 `--date` 与 md/results 是否存在；`replay_viewer.py` 默认 out 是 `docs/private/replay_viewer.html`。
- 非交易日/周末：按下一交易日挂（md 瞬移语义），或等用户确认日期。
- 隐私：数量/金额只进 `scripts/dfcf/snapshots/` 与 `docs/private/`；回复 / md / git 只写股票名/百分比。

## 与 tzzb / 人格 skill 的区别
- 本 skill = **项目工作流**（像 live-order / check-cls-md）：输入 → 文件 → 生成器 → 验证。
- `tzzb-skill` = 同花顺账本的 sum/distill 工作流；`<ledger>-skill`（buchitudou0 / liuyiqing / ...）= 导师人格/规则，由 tzzb-distill 生成；两者都不是本链。
- `market-skill` / `telegraph-skill` = 知识/案例层，无人格；也不是本链。
