# 市况状态向量 v1（2026-11-07，用户批）

> 代码：`scripts/services/market/internal/regime_state.py`；产物：`downloads/market/regime/regime_state.json`（590 天，2024-06-03~2026-11-06）。
> 定位：替代“单标签硬切 skill”的 baseline；`regime_day.py` 仍保留为旧规则版/兼容。

## 输出

每个交易日一行，`as_of = D 15:00`：

- `vector`：趋势 / 广度 / 情绪 / 题材集中度 / 风格 / 外围 六维，每维 `score`（-1~1）+ `raw` 原始值 + `z` 标准化（只用 ≤D 的历史，warmup 标 warmup）。
- `composite`：六维加权（趋势 .25 / 广度 .25 / 情绪 .20 / 题材 .05 / 风格 .10 / 外围 .15；缺失维度按可用权重重归一）。
- `probs`：冰点 / 普跌 / 分化 / 普涨 四状态概率（启发式先验，未校准）。
- `state` / `state_since` / `changed` / `state_conf`：持续性确认后的状态；`hysteresis` 记录候选、概率差、连续天数和状态（stable/pending/flip/fast_flip/stale_flip）。
- `repair` / `flags`：修复日标记；`limit_down_panic` / `broken_rate_high` / `global_risk_off`。
- `missing`：缺数据的维度，不补、不猜。
- `legacy`：旧 `regime_day` 的分级/标签，方便对照。

## 口径

- 广度：全市场上涨占比、涨停/跌停、涨停-跌停差；涨跌停按主板 10%、创业/科创 20%，ST 未单独按 5%（与 regime_day 同口径）。
- 情绪：最高连板、炸板率（最高触板但收盘未封）、昨日涨停今日溢价中位。
- 题材集中度：优先 mood `up` 的题材标签 HHI；没有 mood 日用 SW2021 二级行业代理（标 `industry_proxy`）。
- 风格：中证1000−上证、创业板−上证、20cm−10cm 平均涨幅差。
- 外围：`tradeDate < D` 的最新 NDX/IXIC/HSI/A50（隔夜），没有数据标 missing。
- 概率：广度定主档（沿用旧“普跌/普涨/分化”可见口径），合成分调置信；`panic`（跌停≥30 且涨停<40）单独加冰点权重。**不是校准概率**。
- 持续性：候选状态需连续 2 天且 p≥45%、领先当前 ≥8% 才切；当前状态 p<10% 或极端日（上涨≤15%/≥85%、跌停潮）允许快速切。

## 接入

- `market.compute feature=regime` 同时跑规则版 baseline + 状态向量。
- `chain/common.build_01` 注入前一交易日收盘的状态向量（六维+四概率+变化），明确“只作 02 证据、不硬切 skill”。
- 自测：`scripts/test/regime_state_test.py`（590 天、概率和=1、as-of、hysteresis、11/06 风险偏空、11/02 修复）。

## 不自信点 / 失效条件

- 概率是启发式，没有校准；只能看方向和变化，不能当胜率。
- 行业代理不等于真实题材；mood 只有近期覆盖，早期题材集中度是行业口径。
- ST 未按 5% 涨跌停处理，会把部分 ST 涨停/跌停算错；等有 security_master 历史再补。
- 状态标签仍有单标签味道；路由/选导师不要直接按 `state` 硬切，优先用六维和概率。
