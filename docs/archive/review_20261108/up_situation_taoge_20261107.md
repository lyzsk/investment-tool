# 桃哥 UP 分型与 BS 情境回填（2026-11-07）

零 token；不重跑视频/OCR。输入为已有 `*.vision.json`、md、转写稿和行情。

## 结果

| 项 | 数量 |
|---|---:|
| 日观点/口述样本 | 3,454 |
| 原始 BS 标记（展开 B/S 后） | 1,026 |
| 无效/非股票名称，剔除 | 471 |
| 去重后画面 BS 样本 | 197 |
| A：明确交易分钟 | 9 |
| B：唯一分钟窗口推断 | 0 |
| C：无法定位/区间/价格不符 | 188 |
| as-of 卡 | 9（全部 daily_only，不是 full） |

价格校验：ok 110 / previous_day_inferred 9 / mismatch 78。

## 解释

- A 级 9 张来自画面文字明确给出交易分钟；历史分钟/盘口缺失，所以 quality=daily_only，不冒充盘中情境。
- 没有 B 级：当前“只有一根分钟 bar 的高低覆盖 BS 价”的规则很严格，多数价格会落在多个分钟；不为了凑数放宽。
- C 级保留为日级案例，不进入分钟级买卖规则。
- 视频帧 `t` 是播放秒，不是交易时间；published_day/event_day 分开。
- 持仓高亮不等于买入，日观点不等于成交，outcome 与 situation 分离。

## 产物

- `skills/taoge-skill/persona/samples.jsonl`
- `skills/taoge-skill/persona/up_quality.json`
- 分型实现：`scripts/services/mentor/internal/up_situation_build.py`
- 自测：`scripts/test/up_situation_test.py`

## 下一步

人工抽查 A 级 9 张的时间证据；C 级只用于日级案例/观察。是否用新情境卡重蒸馏，等用户批 token 与范围。
