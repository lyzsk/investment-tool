# signal 判决分层（2026-11-07）

> 目标：signal 只回答"发生了什么"，判决层回答"现在该买、该看、还是该卖"。
> 原则：LLM 退到研究位；盘中机械层零 token；每条判决可回溯到规则、样本、失效条件；仓位由用户定。

## 一、五层

```
L0 信号层    signals.py            发生了什么（S1~S20 / D1~D5 / R1 / W1）
L1 情境层    signal_context.py     在什么天气、什么位置、什么票性
L2 概率层    signal_odds.py        同样情境历史上怎么样（已有；下一步接 similar_days / window_similar / mentor.similar）
L3 判决层    signal_grade.py       a=买/强卖 · b=观察 · c=不买/不卖
L4 执行层    order-skill / 用户    挂单、限价/条件单、T+1、止损
```

### L0 信号层（已有，不改）

- 输入：3 秒盘口、分钟路径、竞价、指数快照、题材快照。
- 输出：事件 `{t, code, name, sig, px, detail, pct, to_up, lim}`。
- 只做事实检测，不做判断；同票同信号 30 分钟去重、推送节流仍在 `Throttle/Pusher`。

### L1 情境层（新，`signal_context.build`）

一次算齐，缺数据写 `missing`，不猜：

| 字段 | 口径 | 数据源 |
|---|---|---|
| time_slot | 竞价/早盘/上午/午后/尾盘/尾盘竞价 | 事件 t |
| gap_pct | 开盘价相对昨收 % | 调用方传 open_px/prev |
| board | 当日 mood≤t 涨停并集的最高连板 | `world_snapshot.themes_union` |
| theme_role | 主线/支线/无题材（当日） | 同上 |
| theme_role_prev / theme_board_prev | 前一日 15:00 的角色/板高 | `world_snapshot.themes_now` |
| theme_phase | 新题材/发酵/退潮/平稳 | 前一日 vs 前两日同题材家数 |
| stock_char | 妖活跃/炸板多/普通/未知 | `stock_character.profile`（前一日，120 日） |
| prev_regime | 冰点/普跌/分化/普涨 + 概率 | `downloads/market/regime/regime_state.json` |
| market_now | 上证/创业板此刻 | `signals.idx_now` |
| limit_pct / is_cb | 10/20/30 / 转债 | 涨停价、代码前缀 |

### L2 概率层（已有 + 待接）

- 已有 `signal_odds.py`：信号×品种×上证红绿的分桶，n≥10 才用，风险信号只报同池基准 `edge1`。
- 已有 `s4a_context.json`：S4a 的 时刻×题材位置×板高 分桶，n≥20 才覆盖。
- 已有 `similar_days.py`：市况+拓扑+状态 13 档，样本 <15 逐级放宽。
- 已有 `window_similar.py`：日级/分钟级 KNN，回答"走到这一步后来怎么样"。
- 已有 `mentor/similar.py`：导师样本五维检索 + Beta-Binomial 收缩 + 样本可见性。
- **下一步**：把后三个接进 `signal_context`/`signal_grade`，作为 `p`, `n`, `similar_days`, `mentor_support` 字段；当前 L3 的分值只用了 L1 情境，L2 概率仍由 `odds_gate` 单独把关。

### L3 判决层（新，`signal_grade.grade`）

- 输入：`ev` + `ctx`。
- 输出：

```json
{
  "grade": "a/b/c",
  "action": "buy/watch/sell/avoid/hold",
  "side": "buy/sell/none",
  "score": 3.0,
  "confidence": 0.8,
  "reasons": ["board_prev_bin=首板(+2)", "..."],
  "invalid_if": ["跌破买价 -1%", "..."],
  "rule_ids": [{"rule_id": "B42", "skill": "taoge-skill", "title": "..."}],
  "note": "样本/来源"
}
```

语义（用户 11/7 定）：

- 买入型信号：`a=买`、`b=观察`、`c=不买（持仓考虑卖）`。
- 卖出型信号：`a=卖`、`b=观察`、`c=不卖（忽略）`。
- 所有 30 个信号都至少有三档；`W1` 是决策窗口，默认 b，不单独当买卖信号。

### L4 执行层（不做自动交易）

- 机械层只给动作、胜率、失效条件；挂单价/仓位由用户定。
- 推送格式：`【类别】a买 ...` / `【类别】c不买 ...`，详见 `compose()`。
- 现有 `order-skill` 继续负责限价/条件单；T+1 可卖性、涨跌停封死、排队成交率在 L2/L4 标注。

## 二、数据流

```
book_snap / mood / index_snap / auction / daily
        ↓
L0 signals.py ── ev ──┐
        ↓             │
L1 signal_context ── ctx ── L3 signal_grade ── ev.grade ── Pusher/compose
        ↑                                      ↑
L2 signal_odds / similar_days / window_similar / mentor.similar
        ↑
rule_index.jsonl（skill 规则） + tzzb_leg_logic.json（导师腿先验）
```

## 三、规则库（`rule_parser.py`）

- 解析 `skills/*/persona/rules_index.md` → `results/_live/rule_index.jsonl`。
- 当前 484 条：✅ 93、⏳ 389、❌ 2。
- 字段：`skill, rule_id, status, title, meta, situation, action, evidence, link, line_no, rule_class, source`。
- 用法：L3 只引用 ✅ 规则；⏳ 规则只作提醒；❌ 规则保留为反例，不进判决。
- 下一步：把 `situation` 编译成标签（市况/板高/题材/股性/时段/缺口），做盘中匹配；当前 `_rules_for` 只是关键词命中，命中率低，v0。

## 四、导师腿先验（`tzzb_leg_logic.py`）

- 12 个 ledger、4,363 条腿；有日线的 BUY 1,850 / SELL 1,820。
- 关键数字：
  - 买入后 T+1 最高相对买价：中位 +3.99%，>0 75.4%；T+1 收盘 >0 49.8%。
  - 卖出后到收盘：中位 −0.27%，>0 40.3%；卖后次日 >0 43.5%。
  - 除土豆（转债 T+0）外，持有中位 1 个交易日。
  - 买入位置：半路 37%、打板 25%、低吸 24%、追高 14%。
  - 卖出时段：早盘 57%、竞价 10%。
- 这些数字进 L3 的 `note` 和 L2 的评估口径；不直接改权重，等回测。

## 五、模块位置与依赖（高内聚低耦合）

| 模块 | 层 | 职责 | 允许依赖 |
|---|---|---|---|
| `engine/decide/kline_similarity.py` | engine | 纯形状/量能/振幅距离、路径分类 | 无业务、无 IO |
| `services/liveline/internal/opponent_model.py` | liveline | 机械位、触及顺序、对手盘行为标签 | engine 纯函数 |
| `services/liveline/internal/signal_context.py` | liveline | 情境包 | 同域 `world_snapshot` / `stock_character` |
| `services/liveline/internal/signal_grade.py` | liveline | a/b/c 判决 | 只读 `results/_live/*.json`，不 import 其他域内部 |
| `services/liveline/internal/rule_parser.py` | liveline（临时） | skill 规则 → `rule_index.jsonl` | 只读 `skills/*/rules_index.md`；跨域资产，下一步可移 mentor 域 |
| `scripts/tools/research/t1_exit.py` | research | T+1 可卖性统计 | 可跨域调用公开函数 |
| `scripts/tools/research/tzzb_leg_logic.py` | research | 导师腿统计 | 只读 `skills/*/samples.jsonl` |

依赖方向：`engine ← liveline(opponent_model)`；`signal_grade` 只读结果文件，不反向依赖 research；research 可以 import engine/liveline 公开函数，但生产链不 import research。

## 六、红线

1. 不用未来数据：L1 只用事件时刻之前的快照；L2 只用 D 之前的结果。
2. n<15/20 的分桶只作线索，不进闸；L3 的 score 不是概率，概率由 L2 提供。
3. 仓位用户定；L3 不给"满仓/半仓"数字。
4. 规则会衰减：✅ 规则 20 个交易日没新证据降权；❌ 规则保留为反例。
5. 每轮改完：`py_compile` + 三个测试 + 一次回放，断言 grade 真的挂上。
