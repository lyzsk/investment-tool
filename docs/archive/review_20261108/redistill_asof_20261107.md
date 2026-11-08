# as-of 重蒸馏 10/19~11/06 完成报告（2026-11-07）

> 范围：芷影/刘忆青/不吃土豆0，3 位导师；10/19~10/23 + 10/27~11/06（10/26 为 pilot，另计）。
> 方式：逐日、3 人一会话；主证据 `results/redistill/asof_cards/<D>/cards.md`，md 只做交叉核对；
> 只做核销/补证据，不新增规则、不改机械触发；索引/版本由驱动器具零 token 刷新。

## 成本

| 项 | 金额 |
|---|---:|
| 10/26 pilot | $17.68 |
| 10/19~11/06 正式跑 | $56.49 |
| **合计** | **$74.17** |

正式跑每天 $1.83~$7.09，平均约 $4.03/天；低于最初按 pilot 线性外推的 $250。

## 产物

- 每天 diff：`results/redistill/diffs/<D>.md`
- 每天前后快照：`results/redistill/before|after/<D>/<ledger>/`
- 每天 done + 成本：`results/redistill/done/<D>.json`
- 版本：`skills_versions/<skill>/v*_<时间>/`，最终版：
  - 芷影 `v095_20261107-1936`
  - 刘忆青 `v097_20261107-1936`
  - 不吃土豆0 `v093_20261107-1936`
- 旧/改/删内容都在 `skills_versions/<skill>/objects/` + 每版 `diff.patch`；回滚用 `withdrawn.md`，不物理删。

## 质量结论

- 改动以“补 as-of 情境/核销/修正 outcome 混用”为主，没有整段重写规则。
- 发现并记录的数据质量问题：cards 同一秒重复计腿（qty/exec_px 偏高），蒸馏以 md/day_positions 为准并保留 legs 可追溯；`daily_only` 卡不冒充盘中情境。
- 后续：每晚 `distill_daily.py` 已默认先生成 as-of 卡；新样本继续按 skill_version 存档。
