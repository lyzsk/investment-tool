# 11/3 架构/代码修改比对表

| 项 | 原来 | 现在 | 影响 | 文件 |
|---|---|---|---|---|
| 输出契约 | 一套 `decision` schema 管 fast/03/04/06；03 是空 `{"type":"object"}` | `base/fast/slow03/slow04/slow06` 分阶段契约；03=辩论、04=候选、06=决策 | 03 不再被强套 `stance/action`，04 不再被压成单票决策 | `scripts/services/liveline/runtime/stage_contracts.py` |
| 校验顺序 | `CC.call` 先按业务 schema 判死，再 `normalize_decision` | 传输层只认 JSON 对象 → 阶段归一化 → 阶段 schema 校验 | 类型漂移不再直接失败；缺字段可定向修 | `claude_call.py`、`stage_contracts.py` |
| 缺字段 | `normalize_decision` 把缺失的 stance/action 等补成 `"null"` | 只返回 `missing`，不补内容；一次定向修复，仍缺就落失败 | 不再伪造字段，失败可追 | `stage_contracts.py`、`mentor_consult.py` |
| 03/04/06 落库 | 全部走 `record_consult` 的 decision 形状 | 03 写 `debate`、04 写 `candidates`、fast/06 写 `decision`；仍写 case/血缘 | 数据底座保留，03/04 可查询 | `mentor_consult.py` |
| fast 失败 | 整条任务中止，04/06 不跑 | fast 失败仍跑 slow；单步失败不阻断下一步；失败落 `.failed.json` + `.raw.md` | viewer 不再只剩“观望” | `planned_dialogues.py`、`full_chain.py` |
| 会话隔离 | fast/base 按 skill 共享 | fast/slow/base 都按 `consult_id` 隔离 | 不同票不再串 01+02 上下文 | `mentor_consult.py`、`full_chain.py` |
| 超时 | 预设写死 120s；慢版 900s | `timeout_s=0` 不硬杀；300s 打报警（建议保留人工/看门狗可杀） | 不再因 120s 杀 DeepSeek | `consult_config.json`、`session.py`、`claude_call.py` |
| pack 体积 | `q.py peers` 直接打印，`_ev` 单席位最多 4896 条，11/2 pack 1.3~2.23MB | `_clean` 去掉内部 `_ev`；required 聚合证据全留，深数据走 `./q` | 同一 peers 1.7MB→7.2KB；002696 pack 约 203KB | `scripts/paperline/q.py`、`decision_pack.py` |
| 条件单 | schema 要求 orders 必须有数字 price + 整数 qty，`市价/剩余/动态` 被判失败 | schema 放宽；`validate_orders` 分离可执行限价单与 `conditional_orders` | 09:35 fast 的 2 限价 + 4 条件单回放通过，0 拒单 | `stage_contracts.py`、`mentor_consult.py` |
| 按需检索 | 额外数据只说“可用 ./q” | `retrieval.on_demand` 明确列出 like/window/wminute/events/sql；prompt 写明“不要求全量硬塞” | 模型知道缺什么去查，而不是等大包 | `decision_pack.py`、`stage_contracts.py` |
| viewer 左侧 | 全部导师或有腿导师；顺序不固定 | 有真实腿的 tzzb skill 全显示；你选的置顶 ★；其余按近20日收益 ASC | 左侧可控，不再十几本乱序 | `replay_viewer.py` |
| viewer 图表 | 预设书只有 codes，分时为空 | codes 纳入图表；你的成交 B/S 叠加；缺 03/04/06 标“缺文件” | 能看到你的成交点和缺失步骤 | `viewer_tpl.html`、`replay_viewer.py` |
| 隐私 | 无硬闸 | 含实盘成交只许写 `docs/private/` 或 `results/`；否则拒绝 | 不误写进 git | `replay_viewer.py` |

## 11/2 链审计结论

- 5 个预设全部 fast 失败；04/06 没跑，属于旧逻辑。
- 03 raw 完整（taoge 奥普转债、芷影光洋股份）；新契约已实测能解析（errors=[]）。
- 04/06 没有原文，不能凭空补；要补只能重跑模型，需另批。
- 详见 `docs/review/live_v2_chain_audit_20261102.md`。
