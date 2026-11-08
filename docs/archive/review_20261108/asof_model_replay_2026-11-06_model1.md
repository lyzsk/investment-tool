# 模型节点回放逐阶段报告

- 目录：`results\_replay\live_2026-11-06_model1`
- `02` 是机械包（market_state/live02），不是模型阶段；`03/04/06` 是模型阶段。
- `slow.json.status=ok` 只代表 06 产出了 stance；某一步 failed 也可能是 ok，所以这里逐阶段列。

| 时点 | 02 机械 | 03 辩论 | 04 候选 | 06 决策 | slow.status | 花费 | failed 文件 |
|---|---|---|---|---|---|---|---|
| 09:35:00 | OK（memory zt 85.0 / now zt 7） | OK | OK | OK | ok | 3.01 | - |
| 09:50:00 | OK（memory zt 85.0 / now zt 15） | FAILED（slow03格式失败: 缺字段=- 错误=['$.confidence.n: 类型应为 integer, 实为 str']） | OK | OK | ok | 0.71 | slow03.failed.json |
| 10:15:00 | OK（memory zt 85.0 / now zt 26） | OK | OK | OK | ok | 1.82 | - |

## 上下文快照

| 时点 | snapshot_id | 现在题材 n | 资金流 | 午间 md | prev_decision |
|---|---|---|---|---|---|
| 09:35:00 | sha1:b17507a8f11a6add1079 | 6 | missing | missing | - |
| 09:50:00 | sha1:c011efdac6ae2447967f | 11 | missing | missing | consult:8947962ca097c1ff |
| 10:15:00 | sha1:97195605e57a9d8cdf93 | 12 | missing | missing | consult:ab10480070b6f845 |

## 结论

- 有 1 个节点存在阶段失败：
  - 09:50:00 slow03: slow03格式失败: 缺字段=- 错误=['$.confidence.n: 类型应为 integer, 实为 str']
- `full_slow` 的设计是单步失败不拖垮后续（03 挂了仍让 04/06 用同一会话继续），所以 `slow.json.status` 仍可能是 ok；这**不等于 03 正常**。
- `02` 机械包只验证 memory/now 存在；02→06 的模型连续性是 03/04/06 三步。
- 资金流 11/06 历史 missing 是预期（当天没采）；午间 md 在 09:50/10:15 也 missing 是预期（11:31/11:38 才发布）。