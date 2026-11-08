# 模型节点回放逐阶段报告

- 目录：`results\_replay\live_2026-11-06_model2`
- `02` 是机械包（market_state/live02），不是模型阶段；`03/04/06` 是模型阶段。
- `slow.json.status=ok` 只代表 06 产出了 stance；某一步 failed 也可能是 ok，所以这里逐阶段列。

| 时点 | 02 机械 | 03 辩论 | 04 候选 | 06 决策 | slow.status | 花费 | failed 文件 |
|---|---|---|---|---|---|---|---|
| 09:35:00 | OK（memory zt 85.0 / now zt 7） | OK | OK | OK | ok | 2.59 | - |
| 09:45:00 | OK（memory zt 85.0 / now zt 14） | OK | OK | OK | ok | 1.75 | - |
| 09:50:00 | OK（memory zt 85.0 / now zt 15） | OK | OK | OK | ok | 0.36 | - |
| 10:00:00 | OK（memory zt 85.0 / now zt 21） | OK | OK | OK | ok | 1.18 | - |

## 上下文快照

| 时点 | snapshot_id | 现在题材 n | 资金流 | 午间 md | prev_decision |
|---|---|---|---|---|---|
| 09:35:00 | sha1:b17507a8f11a6add1079 | 6 | missing | missing | - |
| 09:45:00 | sha1:bd5e07b9c51c9b4d37c5 | 11 | missing | missing | consult:3e289e3640c7ee70 |
| 09:50:00 | sha1:c011efdac6ae2447967f | 11 | missing | missing | consult:75921770ab83a167 |
| 10:00:00 | sha1:a65ef2d2483a68b8f49d | 12 | missing | missing | consult:0d8cbd649925fc4f |

## 结论

- 所有节点的 03/04/06 均无格式/运行失败。
- `02` 机械包只验证 memory/now 存在；02→06 的模型连续性是 03/04/06 三步。
- 资金流 11/06 历史 missing 是预期（当天没采）；午间 md 在 09:50/10:15 也 missing 是预期（11:31/11:38 才发布）。