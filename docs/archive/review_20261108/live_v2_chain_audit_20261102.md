# 11/2 live v2 触发链逐步审计（2026-11-03 晚，只读，不补跑模型）

> 只读 `results/_live/2026-11-02/consult/**`、`planned_state.json`、`live_v2/**`；缺步骤只登记。
> 隐私：03 原文里有用户持仓/数量段，本报告不摘录数量与金额，只记结构与结论。

## 一、planned_state：5 个预设全部在 fast 阶段失败

| 任务 | 时间 | 状态 | 失败原因（原文） |
|---|---|---|---|
| 0924_liuyiqing_xinhua | 09:24:01 | failed | `evidence: 元素 0 < 1` + `confidence: NoneType` |
| 0924_tudou_cb_pair | 09:24:01 | failed | 同上 |
| 0931_zhiying_news | 09:31:01 | failed | 缺 `evidence` / `confidence` |
| 0935_liuyiqing_yang | 09:35:01 | failed | `evidence: 元素 0 < 1` + `confidence: NoneType` |
| 0940_taoge_dip | 09:40:01 | failed | 同上 |

结论：**没有一条预设进入 03→04→06**。旧逻辑 fast 失败直接抛错，`run_task` 未继续 slow，所以 viewer 只剩失败状态。

## 二、consult 目录：实际存在的步骤

| 目录/标的 | 时间 | pack | 01/02 | fast | 03 | 04 | 06 | 说明 |
|---|---|---:|---|---|---|---|---|---|
| liuyiqing/2a3b… 新华百货 | 09:35 | 200KB | ✓ | ✗ | ✓（旧 decision 形状） | ✗ | ✗ | 03 内容完整，但 `case.hypothesis="null"`；04/06 没跑 |
| liuyiqing/a854… 百洋股份 | 09:33 | 1.30MB | ✓ | ✗ | ✗ | ✗ | ✗ | pack 过大；fast 失败 |
| liuyiqing/b439… 新华传媒 | 09:35 | 194KB | ✓ | ✗ | ✗ | ✗ | ✗ | fast 失败 |
| liuyiqing/f2de… 百洋股份 | 09:35 | 1.30MB | ✓ | ✗ | ✗ | ✗ | ✗ | pack 过大；fast 失败 |
| buchitudou0/74f6… 奥普转债 | 12:49 | 179KB | ✗ | ✗ | ✗ | ✗ | ✗ | 旧代码成功后才写 01/02，失败即只剩 pack |
| taoge/a42c… 奥普转债 | 12:49 | 238KB | ✗ | ✗ | raw only | ✗ | ✗ | 03 原文完整，旧 schema 判失败 |
| zhiyingjuexin/e90f… 光洋股份 | 10:45 | 2.23MB | ✗ | ✗ | raw only | ✗ | ✗ | pack 巨大；03 原文完整，旧 schema 判失败 |

## 三、根因（按影响排序）

1. **旧 schema 把 03 辩论判成失败**  
   03 原文用的是 `strongest_bull` / `strongest_bear` / `skill_applicability` / `evidence_layers`，旧 `SCHEMA` 只认 `stance/action/evidence/confidence`。所以 taoge、芷影的 03 全文都在 `slow03.raw.md`，但没有 `slow03.json`，自然没有 04/06。

2. **pack 被内部字段撑爆**  
   `q.py peers` 直接打印 `peers.query()`，把内部 `_ev`（单席位 4896 条历史事件）原样塞进 pack。  
   - 11/2 芷影 pack：2.23MB，其中 `peers` 1.74MB、`龙虎榜.净买前列` 1.22MB。  
   - 11/2 百洋 pack：1.30MB，其中 `retrieval` 1.12MB。  
   这会让 fast/slow 输入巨大、输出被截断，正是“事实包硬塞→缓存读过大”的根因之一。  
   **已修**：`q.py peers` 改为 `P._clean(P.query())`；同一查询 1.7MB→7.2KB；002696 新 pack 约 203KB（retrieval 22KB）。

3. **fast 失败整条任务中止**  
   旧 `run_task` 在 `consult(fast)` 抛错后不再调 `full_slow`，所以即使模型能答 03/04/06，也没有机会跑。

4. **会话按 skill 共享，不按 consult_id**  
   旧 `consult` 把 fast 会话放在 `consult/<skill>/session.json`，`full_slow` 的 base 也放在 `consult/skill/session.json`；同一天不同票会串上下文。  
   **已修**：fast=`<cid>/fast/session.json`，slow=`<cid>/slow/session.json`，base=`<cid>/base/session.json`。

5. **失败不留 01/02**  
   旧 `consult` 成功后才写 pack/01/02；buchitudou0、taoge、芷影目录因此只有 pack 或 raw。  
   **已修**：pack/01/02 在 fast 调用前落盘。

## 四、用新契约回放旧 03 原文（零 token，已实测）

把 `taoge/a42c…/slow03.raw.md` 和 `zhiyingjuexin/e90f…/slow03.raw.md` 的 ```json 块抽出，喂给新的 `stage_contracts.validate_stage("slow03", obj)`：

- 两份都 **errors=[]、missing=[]**；
- `verdict` 取到原 `stance`（如“当前不追”“多空均有依据…”）；
- `skill_fit` 取到 `skill_applicability.overall/verdict`；
- `bull/bear` 取到 `strongest_bull/strongest_bear`，并展开 `claim + evidence`；
- `evidence` 从 `public_verified_evidence` / `evidence_layers` / 嵌套 evidence 补齐。

结论：**新契约能无损读懂旧 03 原文**。但 04/06 没有原文，不能凭空补；要补齐只能重跑模型，需你另批。

## 五、live_v2 signal 触发

`results/_live/2026-11-02/live_v2/` 目录不存在（`decisions.jsonl` / `errors.jsonl` / `session.json` 均无）。登记为：**11/2 signal 线未落任何决策文件**，不是“有失败没看到”。

## 六、要你定的下一步

1. 是否允许把上述两份旧 03 原文**只做文件级重解析**，写成 `slow03.recovered.json`（带 `recovered_from` 标记，不写业务 DB、不调用模型），让 viewer 能看到 11/2 的 03？
2. 11/2 的 04/06 是否另批一次重跑（我只建议补 1 条最关键的，不批量）。
3. 今晚 09:35 验收只跑一次；跑完我会把 fast/03/04/06 是否齐、raw/failed 是否落盘、pack 体积、viewer 展开情况一并报给你。

## 不自信点

- 11/2 `liuyiqing/2a3b…/slow03.json` 是旧 decision 形状，不是新 debate；我只读结构，没有改写。
- 03 raw 内容含用户持仓段，本报告刻意不摘录；如要展示给 viewer，仍应只落 `docs/private`/`results`。
- `live_v2` 目录缺失不等于 signal 没触发；可能是当天只跑了 consult 线，需看总控日志才能区分“没触发”和“触发了没落盘”。
