# live v2 schema 重做：原来 vs 现在（2026-11-03）

## 一句话

原来是**一套 decision schema 管 03/04/06**，先校验后归一化，缺字段用 `"null"` 补；现在是**传输/解析/阶段契约分层**，先归一化再校验，缺字段只报 `missing`，03 落辩论、04 落候选、06 落决策。数据底座保留，链不再被一步格式错误整条打断。

## 原来的问题

| 位置 | 原实现 | 后果 |
|---|---|---|
| `claude_call.call(json_schema=SCHEMA)` | 模型原始输出先按 decision schema 校验 | `evidence` 是字符串、`confidence` 是字符串这类可修类型直接判失败 |
| `session.ask` | 会话层把 schema 错误当硬错，重试整份 prompt | 慢、烧缓存；超时被误报成“缺 evidence/confidence” |
| `mentor_consult.SCHEMA` | 一套 `stance/action/evidence/confidence/invalid_if/next_check` | 03 辩论、04 候选被迫装成“决策” |
| `full_chain.SLOW03_SCHEMA` | `{"type":"object"}` 空契约 | 03 没有字段约束，后面 `record_consult` 又强取 `stance`，只能靠 `normalize_decision` 补 `"null"` |
| `normalize_decision` | 缺 stance/action/invalid_if/next_check 写 `"null"` | 伪造字段，违反“不编造” |
| 失败处理 | fast 失败整条任务中止；只有成功才落 03/04/06 | viewer 看不到 02→06，只剩一句“观望” |
| 超时 | 预设任务写死 120s | DeepSeek 未返回就杀，重试同一大 prompt |

## 现在的四层

1. **传输层** `claude_call.call`
   - 只要求 JSON 信封；`extract_json_block` 接受 ```json / ```JSON / 裸 JSON / 前后带说明的 JSON。
   - `timeout=None` 时不硬杀；`alarm_s` 到点打印报警（v2 fast/slow 设 `timeout_s=0`，300s 报警）。
2. **阶段契约层** `stage_contracts.py`
   - `base`：只建立 01+02 上下文，不先做一次决策。
   - `fast` / `slow06`：decision（stance/action/evidence/confidence/invalid_if/next_check/orders）。
   - `slow03`：debate（bull/bear/evidence/skill_fit/verdict/confidence/invalid_if）。
   - `slow04`：candidates（main/candidates/confidence/invalid_if）。
   - 每阶段独立 prompt 契约，模型不再猜“这一步该输出什么”。
3. **归一化层**
   - 别名：view/opinion→stance，suggestion/plan→action，strongest_bull→bull，applicability→skill_fit，primary→main 等。
   - 类型：字符串→数组、字符串 confidence→`{raw}`、orders 数值化。
   - **缺字段不补内容**，返回 `missing`；只做一次定向修复 prompt（只给缺失字段 + 上一答原文），不重放 123KB 事实包。
4. **数据底座层** `record_consult`
   - 03 写 `debate`、04 写 `candidates`、fast/06 写 `decision`；
   - 仍写 `case_record` / `source_manifest` / `context` 血缘，viewer 能展开 01→02→03→04→06 的 JSON 和原文；
   - 失败写 `*.failed.json` + `*.raw.md`，不再用空对象装成成功。

## 额外根因：pack 被内部字段撑爆

- `q.py peers` 之前直接打印 `peers.query()`，把 `_ev`（单席位最多 4896 条历史事件）原样塞进 pack。
- 11/2 芷影 pack 2.23MB，其中 `peers` 1.74MB、`龙虎榜.净买前列` 1.22MB；百洋 pack 1.30MB。
- 已改为 `P._clean(P.query())`；同一查询 1.7MB→7.2KB，002696 新 pack 约 203KB（retrieval 22KB）。
- 这不是砍证据：required 聚合证据（关键价位/题材/案例/形态/席位统计）全保留；`_ev` 只是内部逐条事件数组，模型需要时用 `./q like / window / wminute / events / sql` 按需查。
- `retrieval.on_demand` 已显式列出可查入口，prompt 也写明“pack 只放决策必需聚合，不要求全量硬塞”。
- 同时 fast/slow/base 会话都按 `consult_id` 隔离，不再按 skill 共享串票；pack/01/02 在 fast 调用前落盘。

## 对明天盘中的直接影响

- 02 固定是代码生成的事实包；03/04/06 每一步都有独立结构和原文，viewer 可逐步展开。
- 单步失败不阻断后续：03 失败仍跑 04/06；06 成功才写 `slow.json`，否则写 `slow_partial.json` 并保留失败步骤。
- 快版不再因 120s 被杀；慢版不再因一次类型漂移整条消失。
- 数据底座没有丢：反而把 03 的辩论、04 的候选也变成了可查询的 case，不再硬塞进 decision。

## 不自信点

- 无硬超时意味着 API 真卡住会占住会话；建议保留“报警 + 人工/看门狗可杀”，不要真的无限等。
- `stage_contracts` 的 schema 仍是最小 JSON Schema 子集，复杂嵌套只校验到当前用到的层级。
- 09:35 验收只跑一次，不能代表所有 skill；后续用真实盘中样本继续核。
