# UP 真实内容沉淀框架（2026-11-07）

> 用户批：桃哥按此框架做；日观点不按视频发布时间套 as-of，只有可定位的画面 BS 才重建盘中情境。

## 与 chain/tzzb 的边界

- chain = 项目模拟决策，按用户看盘/预设触发时间运行；
- tzzb = 真实买卖腿，按 `record_time/first_t` 重建情境；
- UP = 真实视频观点 + 抽帧证据；发布日、操作日、视频播放秒是三种不同时间，不能混用。

## 样本类型

| kind | 内容 | 是否生成盘中 situation |
|---|---|---|
| `day_view` | 大盘/题材/明日方向的日观点 | 否 |
| `spoken_stock` | 个股观点/口述操作，时段不明则 unknown | 否（除非明确时间） |
| `frame_bs` | 画面 B/S 点与价格 | 仅 A/B 级 |
| `holding_snapshot` | 持仓页/自选高亮 | 否，不冒充成交 |

## 画面 BS 证据分级

- **A**：画面/文字有明确交易时间；
- **B**：只有 BS 价，但当日只有一根分钟 bar 的高低覆盖该价，可标 `inferred_minute`；
- **C**：多个分钟都覆盖、价格对不上日线、股票名缺失等，保留日级案例，不生成 as-of 卡。

`video_t` 永远是视频播放秒，不是交易时间。`published_day` 与 `event_day` 分开；回顾历史 BS 时两者可不同。

## 产物与复用

- `up_samples_build.py`：日观点/口述样本；
- `up_situation_build.py`：画面 BS 去重、价格校验、时间定位、as-of 卡；
- `skills/<up>-skill/persona/up_quality.json`：A/B/C、time_precision、as-of 覆盖率；
- 现有 `up_case_log.py` / `up_ops_stats.py` / `up_fingerprint.py` 保留，不改口径。

as-of 卡复用 `world_snapshot.market_context`：A股指数 + 日经/KOSPI/恒生科技 + A50/小纳指 + 隔夜；`outcome` 单独放，不能当情境引用。

## 质量门槛

- 持仓高亮不等于买入；
- 口述观点不等于真实成交；
- 多个分钟窗口不猜；
- 缺价格/数量不补；
- 日观点不参与分钟级买卖规则；
- A/B 卡才能支撑盘中规则，C 只进日级案例/观察。

自测：`scripts/test/up_situation_test.py`。
