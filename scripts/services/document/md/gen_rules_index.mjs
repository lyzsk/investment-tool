// gen_rules_index.mjs — rules.md ### Xnn 头 → rules_index.md(B3 上下文分级加载, 2026-10-03)
// 定位: rules.md 全量 525KB 禁进 context; 常驻=元指令+profile+本索引, 需要某条全文时
//   grep -n "^### B57" skills/taoge-skill/persona/rules.md 按行号区间捞取。
// 用法: node scripts/services/document/md/gen_rules_index.mjs(幂等, rules.md 变更后随时重跑; chain 驱动器每轮自动重建)
//   [--skill taoge] 泛化到任意 persona skill(成长触发器立法: rules.md>15KB 建 index)
//   --embed        追加 bge-m3 向量层 → 同名 .vec.json(本地 ollama, 失败仅告警不阻断索引)
//   --query "文本" [--top N]  语义检索 top-N 条(读 .vec.json 余弦, 不重建索引)
// 产物: skills/<skill>/persona/rules_index.md; 出口 0=ok 1=rules.md 读取/解析异常
import fs from "node:fs";

const arg = (k, d) => { const i = process.argv.indexOf("--" + k); return i > -1 ? process.argv[i + 1] : d; };
const SKILL = arg("skill", "taoge");
// 10/11 土豆 persona 子层已拍平(用户令), 全员统一 skills/<skill>-skill/persona/, 原子目录回落逻辑已删
const _base = `skills/${SKILL}-skill/persona`;
const RULES = `${_base}/rules.md`;
const OUT = `${_base}/rules_index.md`;

const text = fs.readFileSync(RULES, "utf8");
const rows = [];
let cur = null;   // 当前 rule, 正文行顺收(取前 2 条要点做备注, 防 C6 式"标题零信息"漏捞)
let lineNo = 0;
for (const raw of text.split("\n")) {
    lineNo++;
    const line = raw.replace(/\r$/, "");   // PC2 git autocrlf=CRLF, .不匹配\r 会全灭(10/4 实测)
    // 10/11 兼容三种规则头: "### R1 标题 [标签]"(桃哥/多数导师) | "#### R1 …"(量化小号, ### 作分区) |
    //   列表式 "- **A1 标题** `[标签]` 正文" / "- **L1 标题**: 正文"(天哥/卢本圆)
    const m = line.match(/^#{3,4} ([A-Z]+\d+) (.*)$/);
    const li = !m && line.match(/^- \*\*([A-Z]+\d+) ([^*]+)\*\*\s*(?:`\[([^\]]*)\]`)?\s*:?\s*(.*)$/);
    if (li) {
        const [, id, title, tags, body] = li;
        cur = { id, title: title.trim(), tags: tags || "", notes: body ? [body.length > 48 ? body.slice(0, 48) + "…" : body] : [], line: lineNo };
        rows.push(cur);
        continue;
    }
    if (m) {
        const [, id, rest] = m;
        const t = rest.match(/^(.*?)\s*\[([^\[\]]*)\]\s*$/);   // 末组 [...]=验证状态标签
        cur = { id, title: t ? t[1] : rest, tags: t ? t[2] : "", notes: [], line: lineNo };
        rows.push(cur);
        continue;
    }
    const tsm = cur && line.match(/^\s*-\s*(?:\*\*)?时间状态(?:\*\*)?[:：]\s*(.*)$/);   // 10/17 晚: 规则时间状态(rule_time_state.py)进索引, 不占要点
    if (tsm) {
        const lv = tsm[1].match(/最后验证 \d{4}-(\d{2}-\d{2})/), st = tsm[1].match(/状态 (\S+)/);
        cur.ts = `⏱${lv ? "验" + lv[1] : ""}${st ? "·" + st[1] : ""}`;
        continue;
    }
    const sim = cur && line.match(/^\s*-\s*\*\*情境卡\*\*[:：]\s*`([^`]+)`/);   // 11/11: 情境卡=主索引
    if (sim) {
        try { cur.sit = JSON.parse(sim[1]); } catch { /* 坏卡不影响索引 */ }
        continue;
    }
    const rm = cur && line.match(/^\s*-\s*规则[:：]\s*(.*)$/);   // 11/11: 动作行全文(不被 notes 的 48 字截断)
    if (rm) cur.rule = rm[1].trim();
    if (!cur || cur.notes.length >= 2) continue;
    const s = line.replace(/^\s*-\s*/, "").replace(/\*\*/g, "").trim();
    if (!s || s.startsWith("出生日") || s.startsWith("![")) continue;   // 画面回填/图片=溯源噪声
    cur.notes.push(s.length > 48 ? s.slice(0, 48) + "…" : s);
}
if (!rows.length) { console.error("未解析到任何 ### Xnn 规则头, rules.md 格式变了?"); process.exit(1); }

// 状态标签归并: md验证=已验证, 待验证/话术=未验证, 已证伪/已失效=反例(索引里保留=反例优先立法)
const cls = (tags) => /已证伪|已失效/.test(tags) ? "❌" : /md 验证|回测/.test(tags) ? "✅" : "⏳";
const groups = {};
for (const r of rows) (groups[r.id[0]] = groups[r.id[0]] || []).push(r);

const out = [`# rules_index.md — ${SKILL} 决策规则索引(B3 分级加载; 生成于 ${new Date().toISOString().slice(0, 16).replace("T", " ")})`,
    `> 源: rules.md(${rows.length} 条/${(text.length / 1024).toFixed(0)}KB)。本索引=常驻; **禁全量读 rules.md**。`,
    `> 捞全文: grep -n "<编号> " ${RULES} 得行号, 读到下一条规则前(10/11 修: 原写死 taoge 路径)。`,
    `> 标记: ✅=已验证(md) ⏳=待验证/话术 ❌=已证伪/已失效(反例优先, 保留); ⏱验MM-DD·状态=最近证据日 + 活跃/待复核(20 个交易日没新证据, 用时降权)/已否定(保留不删)`, ""];
const sitText = (sit) => Object.keys(sit)
    .filter((k) => k !== "exclude" && Array.isArray(sit[k]) && sit[k].length)
    .map((k) => `${k}=${sit[k].join(",")}`).join(" / ");
for (const letter of Object.keys(groups).sort()) {
    out.push(`## ${letter} 类(${groups[letter].length} 条)`);
    for (const r of groups[letter]) {
        if (SKILL === "market" && r.sit) {   // 11/11 用户令: 情境卡升主索引; ⏱ 降为末尾元数据
            const ex = (r.sit.exclude || []).length ? `；不适用=${r.sit.exclude.join(",")}` : "";
            const act = (r.rule || r.notes[0] || "").replace(/^规则[:：]\s*/, "").slice(0, 160);
            const meta = r.ts ? ` (${r.ts})` : "";
            out.push(`- ${r.id} ${cls(r.tags)} 情境: ${sitText(r.sit)}${ex}｜标题: ${r.title} → 动作: ${act}${meta} [→正文](rules.md#L${r.line})`);
        } else {
            out.push(`- ${r.id} ${cls(r.tags)} ${r.title}｜${r.tags}${r.ts ? "｜" + r.ts : ""}${r.notes.length ? " → " + r.notes.join("；") : ""} [→正文](rules.md#L${r.line})`);
        }
    }
    out.push("");
}
const _qi = process.argv.indexOf("--query");
if (_qi === -1) {   // 检索模式纯读(不重写索引/不打印构建行)
    // 10/19: 只有"生成于"时间戳变了就不重写(原每晚 20 多个索引文件 git 里只差一行时间)
    const strip = (s) => s.replace(/生成于 [\d: -]+/, "");
    let prevT = null;
    try { prevT = fs.readFileSync(OUT, "utf8"); } catch { /* 首次 */ }
    if (prevT === null || strip(prevT) !== strip(out.join("\n"))) fs.writeFileSync(OUT, out.join("\n"));
    console.log(`rules_index.md: ${rows.length} 条, ${(out.join("\n").length / 1024).toFixed(1)}KB(源 ${(text.length / 1024).toFixed(0)}KB)`);
    console.log(`JSON:${JSON.stringify({ rules: rows.length, outKB: +(out.join("\n").length / 1024).toFixed(1), srcKB: +(text.length / 1024).toFixed(0) })}`);
}

// ---------- 向量检索层(2026-10-07 建, bge-m3 本地 ollama; rules_index 捞不准时的语义兜底) ----------
const VEC = OUT.replace(/\.md$/, ".vec.json");
const embedText = (r) => `${r.id} ${r.title} ${r.tags} ${r.notes.join("；")}`;

async function buildVec() {
    const { embed } = await import("../../../models/local_llm.mjs");
    const texts = rows.map(embedText);
    const vecs = await embed(texts);                       // 逐条顺序对位
    fs.writeFileSync(VEC, JSON.stringify({ skill: SKILL, model: "bge-m3", dims: vecs[0].length,
        vecs: Object.fromEntries(rows.map((r, i) => [r.id, vecs[i]])) }));
    console.log(`vec 层: ${rows.length} 条 × ${vecs[0].length} 维 → ${VEC}`);
}

async function query(q, top) {
    const { embed } = await import("../../../models/local_llm.mjs");
    const idx = JSON.parse(fs.readFileSync(VEC, "utf8"));  // 缺 .vec.json = 先 --embed
    const [qv] = await embed([q]);
    const scored = Object.entries(idx.vecs).map(([id, v]) => {
        let dot = 0, na = 0, nb = 0;
        for (let i = 0; i < v.length; i++) { dot += v[i] * qv[i]; na += v[i] * v[i]; nb += qv[i] * qv[i]; }
        return [id, dot / (Math.sqrt(na) * Math.sqrt(nb) || 1)];
    }).sort((a, b) => b[1] - a[1]).slice(0, top);
    const byId = Object.fromEntries(rows.map((r) => [r.id, r]));
    for (const [id, s] of scored) {
        const r = byId[id];
        console.log(`${s.toFixed(4)}  ${id} ${r ? r.title : ""} [→正文](rules.md#L${r ? r.line : "?"})`);
    }
}

const qi = process.argv.indexOf("--query");
if (qi > -1) {                                    // 检索模式: 只读 vec, 不写索引
    query(process.argv[qi + 1], +arg("top", 5)).catch((e) => { console.error(e.message); process.exit(1) });
} else if (process.argv.includes("--embed")) {
    buildVec().catch((e) => console.error(`vec 层失败(索引不受影响): ${e.message}`));
}
