# as-of 样本卡质量抽查（2026-11-07，零 token）

> 对象：`skills/{zhiyingjuexin,liuyiqing,buchitudou0,taoge}-skill/persona/samples.jsonl`
> 检查：quality 分布、卡片日期覆盖、`situation`/`outcome` 是否混放、桃哥 A 级卡时间证据。

## 结果

| skill | 总样本 | none | daily_only | minute_only | minute_panel | full | 有卡天数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 芷影 | 739 | 689 | 23 | 0 | 4 | 23 | 19 |
| 刘忆青 | 324 | 277 | 14 | 2 | 3 | 28 | 21 |
| 不吃土豆0 | 406 | 370 | 21 | 1 | 1 | 13 | 18 |
| 桃哥 | 3,651 | 3,642 | 9 | 0 | 0 | 0 | 4 |

- `situation` 里混入 `outcome` 的违规：**0**（四家全查）。
- 三家 tzzb 的 full 卡从 **2026-10-26** 起连续；10/21~10/23 是 minute_panel/minute_only；10/19~10/20 是 minute_only/daily_only。和重蒸馏起点 10/19 一致。
- 桃哥只有 **9 张 A 级卡，全部 daily_only**：有明确视频分钟但缺历史分钟/盘口/情绪，只能做日线级案例，**不得进分钟规则**；C 级 188 张只保留日级案例。
- 已知数据质量：10/26 福新转债 111012 原始 `bs_leg` 5 条×200=1000 张，与 md 600 张不一致（同秒多条、价格略差）。蒸馏以 md 为准；卡片保留 `legs` 可追溯，不自动去重。

## 结论

- 样本卡结构合格，situation/outcome 分离；full/minute/daily 分级和重蒸馏窗口匹配。
- 桃哥的 9 张 A 卡是“有分钟标记但无盘中数据”，不能当 full 卡用；日观点/持仓高亮仍不冒充成交。
- 置信 高（机械统计全量 5,120 条样本）；不自信点：quality 标签本身来自 samples_build 的启发式，未逐张人工核 1,874 张非 none 卡的原始盘口。
