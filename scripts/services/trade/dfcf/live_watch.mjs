// live_watch.mjs — 盘中盯盘(2026-10-12 建; 同日用户令: 不只盯持仓, 要看指数/方向/板块, 与 skill 链"先市况→再方向→后个股"同理; 项目目的=短线)
// 三层, **不另起行情请求, 复用 paper 线**(用户 10/12: 整个项目一体, 高内聚低耦合): 状态落 scripts/dfcf/snapshots/live/<日期>.json + .md(隐私区)
//   ① 大盘: 读 paper 当日最新时段 facts/<日期>/<时段>/facts.md 的「市场扫描」段(scan.mjs 每个时段现拉: 涨跌幅榜/连板梯队/跌停/板块), 零额外请求;
//      指数: 10/15 起走 snapshot.mjs 共享缓存(带前缀代码 sh000001 等, 与 paper 线同一份缓存/同一套请求层), 本脚本不再自发指数请求
//   ② 方向: 同上 facts 的板块榜 + 当日链 02 共识方向(results/*_chain/live-<日>/02_analysis.md, 15 分钟重读)
//   ③ 个股: --codes 持仓/关注票, 每只自建 1 分钟线/均价/量能节奏(相对昨日同进度)/行情类型(趋势上涨/震荡/趋势下跌)
// 信号(去重, 落 alerts): 个股 突破昨高/跌破昨低/日内新高/站回或跌破均价/量能翻倍/类型切换; 大盘 指数翻红翻绿/涨停家数骤变 —— 即"挂单该动"的触发点
//   10/15 均价穿越去抖(贴线反复刷屏): 偏离均价 ≥VW_BAND 才算换边(滞回), 同方向 VW_COOL_MIN 分钟内只报一次
// Claude 被问挂单时直接读 .md, 一分钟内出方案; 交易日盘中跑, 午休空转, --until 到点退出
// 用法: node scripts/services/trade/dfcf/live_watch.mjs [--stocks 002714[,600xxx]] [--every 15] [--until 1501] [--once]
//   --stocks 缺省=读 scripts/dfcf/snapshots/live/watchlist.txt(逗号/换行分隔, 隐私区), 再缺省=002714
//   10/14 起交易日 09:10 由 Windows 计划任务 LiveWatch 自动启动(wscript //B 无窗口); 非交易日(当天 md 不存在)直接退出; 同日已有一个在跑则退出
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { snapMany } from "../../../paperline/vendor/snapshot.mjs";
import * as AR from "../../../utils/lib/a_rules.mjs";   // 10/16 晚: 成交量单位/涨跌停价统一规则
import { futuresMd } from "../../../services/market/quotes/futures.mjs";
import { loadAuction, auctionMd } from "../../../utils/lib/auction.mjs";   // 10/18: 集合竞价过程(和 paper 链读同一份, collect_auction.py 每轮写)   // 10/16: 期货(国内股指/农产品/能化+外围), 每 5 分钟刷一次

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const PY = fs.existsSync(path.join(ROOT, "scripts", ".venv", "Scripts", "python.exe"))
    ? path.join(ROOT, "scripts", ".venv", "Scripts", "python.exe")
    : path.join(ROOT, "scripts", "venv", "Scripts", "python.exe");
const arg = (k, d) => { const i = process.argv.indexOf("--" + k); return i > 0 ? process.argv[i + 1] : d; };
const WL = path.join(ROOT, "scripts", "dfcf", "snapshots", "live", "watchlist.txt");
if (!arg("stocks", "")) {   // 10/29: watchlist.txt 停在 10/26 持仓没人更新 → 启动先按最新收盘快照(和实盘线同一份)重写; 失败就用旧文件
    try {
        console.log(execFileSync(PY, ["-X", "utf8", path.join(ROOT, "scripts", "services", "trade", "dfcf", "sync_watchlist.py")],
            { cwd: ROOT, encoding: "utf8", windowsHide: true, timeout: 60000 }).trim());
    } catch (e) {
        console.log("sync_watchlist 失败, 用旧 watchlist.txt: " + String(e.message || e).slice(0, 200));
    }
}
const CODES = arg("stocks", fs.existsSync(WL) ? fs.readFileSync(WL, "utf8").split(/[,\s]+/).filter((x) => /^\d{6}$/.test(x)).join(",") || "002714" : "002714")   // 不能叫 --codes: import snapshot.mjs 时它的 CLI 见 --codes 就会执行并退出
.split(",").filter(Boolean);
// 10/15: 关联妖股(scripts/services/trade/dfcf/related_yao.mjs 按持仓自动挑: 同行业/同概念/统计同向或跷跷板), 取 ≤今天最新一份; 只看行情不出个股信号
const RELATED = (() => {
    const fs_ = fs.readdirSync(path.join(ROOT, "scripts", "dfcf", "snapshots", "live")).filter((f) => /^related_\d{4}-\d\d-\d\d\.json$/.test(f) && f.slice(8, 18) <= new Date().toLocaleDateString("sv-SE")).sort();
    if (!fs_.length) return [];
    try {
        const j = JSON.parse(fs.readFileSync(path.join(ROOT, "scripts", "dfcf", "snapshots", "live", fs_[fs_.length - 1]), "utf8"));
        return Object.entries(j.holdings || {}).flatMap(([h, v]) => (v.related || []).map((r) => ({ ...r, holding: h, asof: j.day })));
    } catch { return []; }
})();
const EVERY = +arg("every", 15) * 1000;
const UNTIL = +arg("until", 1501);
const day = new Date().toLocaleDateString("sv-SE");
const OUT = path.join(ROOT, "scripts", "dfcf", "snapshots", "live");
fs.mkdirSync(OUT, { recursive: true });
const fJson = path.join(OUT, `${day}.json`), fMd = path.join(OUT, `${day}.md`);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const hm = () => { const d = new Date(); return d.getHours() * 100 + d.getMinutes(); };
const r2 = (x) => Math.round(x * 100) / 100;
const INDEXES = [["sh000001", "上证"], ["sz399001", "深成"], ["sz399006", "创业板"], ["sh000688", "科创50"], ["sh000300", "沪深300"]];

// 指数: 10/15 改走 snapshot.mjs 共享缓存(带前缀代码; 000001 不带前缀=平安银行), 腾讯批量→多源兜底, 与 paper 线共用请求层
async function indexes() {
    const snaps = await snapMany(INDEXES.map((x) => x[0]), 0);
    const out = [];
    for (const [sym, name] of INDEXES) {
        const s = snaps[sym];
        if (!s || s.error || !(s.last > 0)) continue;
        out.push({ sym, name, last: s.last, pct: s.pct, high: s.high, low: s.low, amtYi: s.amt ? r2(s.amt / 1e8) : null });
    }
    if (!out.length) throw new Error(Object.values(snaps).map((s) => s?.error).filter(Boolean)[0] || "指数快照全空");
    return out;
}

// 均价穿越去抖(10/15): 滞回带+同方向冷却。返回 null 或 "上"/"下"(该报的新方向); o 上记 vwapSide/vwAlertAt
const VW_BAND = 0.002, VW_COOL_MIN = 10;
function vwapCross(o, last, vwap, nowMs = Date.now()) {
    if (!(vwap > 0) || !(last > 0)) return null;
    const side = last >= vwap * (1 + VW_BAND) ? "上" : last <= vwap * (1 - VW_BAND) ? "下" : o.vwapSide || null;   // 贴线(±0.2% 内)=维持原边
    const prev = o.vwapSide;
    o.vwapSide = side;
    if (!prev || !side || side === prev) return null;
    o.vwAlertAt = o.vwAlertAt || {};
    if (nowMs - (o.vwAlertAt[side] || 0) < VW_COOL_MIN * 60e3) return null;   // 同方向冷却内不再报
    o.vwAlertAt[side] = nowMs;
    return side;
}
// paper 线最新时段的市场扫描(scan.mjs 产物, facts.mjs 拼进 facts.md); 返回 {slot, md}
function paperScan() {
    const dir = path.join(ROOT, "scripts", "paperline", "vendor", "facts", day);
    if (!fs.existsSync(dir)) return null;
    const slots = fs.readdirSync(dir).filter((x) => /^\d{4}$/.test(x) && fs.existsSync(path.join(dir, x, "facts.md"))).sort();
    if (!slots.length) return null;
    const slot = slots[slots.length - 1], txt = fs.readFileSync(path.join(dir, slot, "facts.md"), "utf8");
    const i = txt.indexOf("# 市场扫描");
    if (i < 0) return { slot, md: "(该时段 facts 无市场扫描段)" };
    const sec = txt.slice(i).split("\n");
    const pick = (name, n) => { const k = sec.findIndex((l) => l.startsWith("## " + name)); return k < 0 ? [] : sec.slice(k, k + n).filter((l) => !l.startsWith("来源")); };
    return { slot, md: [sec[0], ...pick("连板梯队", 8), ...pick("跌停榜", 2), ...pick("板块榜", 5), ...pick("涨跌幅榜", 8)].join("\n") };
}
// 当日链 02 共识方向(15 条链各自的 directions, 按出现次数排序)
function chainConsensus() {
    const d8 = day.replaceAll("-", ""), cnt = {}, states = {};
    for (const dir of fs.readdirSync(path.join(ROOT, "results")).filter((x) => x.endsWith("_chain"))) {
        const f = path.join(ROOT, "results", dir, `live-${d8}`, "02_analysis.md");
        if (!fs.existsSync(f)) continue;
        const blocks = fs.readFileSync(f, "utf8").match(/`{3}contract\s*\n([\s\S]*?)`{3}/g) || [];
        try {
            const c = JSON.parse(blocks[blocks.length - 1].replace(/`{3}contract\s*\n|`{3}/g, ""));
            states[c.market_state] = (states[c.market_state] || 0) + 1;
            for (const x of c.directions || []) { const k = String(x).split(/[(（/·]/)[0].trim(); cnt[k] = (cnt[k] || 0) + 1; }
        } catch { /* 坏契约跳过 */ }
    }
    return { states, directions: Object.entries(cnt).sort((a, b) => b[1] - a[1]).slice(0, 10) };
}
// 个股 30 日股性 + 昨日 + 结构位(归档 downloads/quotes/daily/<code>.json; 缺档=只给实时)
// 10/14: 启动时先用 kline.mjs 增量刷新归档(原归档停在 10/09, "昨高"一直显示 10/09 的 41.70 而非 10/12 的 42.22)
function refreshDaily(codes) {
    try {
        execFileSync("node", [path.join(ROOT, "scripts", "services", "market", "quotes", "kline.mjs"), "--codes", codes.join(",")],
            { cwd: ROOT, stdio: "ignore", timeout: 120_000, windowsHide: true });
    } catch { /* 刷新失败=用旧档, 下面会标注日线截止日 */ }
}
const MA_N = [5, 10, 20, 30, 60, 120, 144, 300];   // 10/14 用户定
// 10/18 晚: 前一交易日的 indicators.jsonl(三态 / 箱体 / EMA / 止损候选), 按 6 位代码索引; 没有 = 空(只少一行, 不影响盯盘)
let _ind = null;
function indicatorsPrev() {
    if (_ind) return _ind;
    _ind = {};
    try {
        const base = path.join(ROOT, "downloads", "market");
        const d = fs.readdirSync(base).filter((x) => x < day && fs.existsSync(path.join(base, x, "indicators.jsonl"))).sort().at(-1);
        if (d) for (const l of fs.readFileSync(path.join(base, d, "indicators.jsonl"), "utf8").split("\n")) {
            if (!l) continue;
            const x = JSON.parse(l);
            if (CODES.includes(x.symbol.slice(2))) _ind[x.symbol.slice(2)] = x;
        }
    } catch { /* 缺档不致命 */ }
    return _ind;
}
function stockStats(code) {
    const f = path.join(ROOT, "downloads", "quotes", "daily", `${code}.json`);
    if (!fs.existsSync(f)) return null;
    const k = JSON.parse(fs.readFileSync(f, "utf8")).klines.filter((x) => x.d < day);
    const w = k.slice(-31), q = (xs, p) => { const s = [...xs].sort((a, b) => a - b); return r2(s[Math.round(p * (s.length - 1))]); };
    const amp = [], oh = [], ol = [];
    for (let i = 1; i < w.length; i++) { const p = w[i - 1].c, c = w[i]; amp.push((c.h - c.l) / p * 100); oh.push((c.h / c.o - 1) * 100); ol.push((c.l / c.o - 1) * 100); }
    const last = k[k.length - 1];
    const ma = (n) => (k.length >= n ? r2(k.slice(-n).reduce((s, x) => s + x.c, 0) / n) : null);
    const k5 = k.slice(-5);
    return { prevHigh: last.h, prevLow: last.l, prevVol: last.v, lastDay: last.d, amp50: q(amp, .5), amp75: q(amp, .75), oh50: q(oh, .5), oh75: q(oh, .75), ol50: q(ol, .5), ol25: q(ol, .25),
        ma: Object.fromEntries(MA_N.map((n) => [n, ma(n)])),
        hi5: Math.max(...k5.map((x) => x.h)), lo5: Math.min(...k5.map((x) => x.l)) };
}

// 10/14: 今日 UP 视频(卢本圆常 08:00 前后发盘中实战稿, 转写在 results 里, 要到晚上 check md 才进 md——盘中挂单靠这里看到)
const UP_MIDS = [["625315686", "桃哥"], ["1372241958", "趋势天哥"], ["550494308", "卢本圆"]];
function todayVideos() {
    const dir = day.replace(/-/g, "."), out = [];
    for (const [mid, nm] of UP_MIDS) {
        const d = path.join(ROOT, "results", "bilibili", mid, dir);
        if (!fs.existsSync(d)) continue;
        for (const f of fs.readdirSync(d).filter((x) => /^BV\w+\.txt$/.test(x))) {
            const txt = fs.readFileSync(path.join(d, f), "utf8").replace(/\s+/g, " ").trim();
            if (txt) out.push({ who: nm, path: path.relative(ROOT, path.join(d, f)).replace(/\\/g, "/"), head: txt.slice(0, 300) });
        }
    }
    return out;
}
function elapsed() {
    const d = new Date(), m = d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
    return Math.min(Math.max(m - 570, 0), 120) + Math.min(Math.max(m - 780, 0), 120);
}

const state = { day, stocks: {}, alerts: [], market: {}, consensus: chainConsensus(), updated: null };
let consensusAt = Date.now();
if (fs.existsSync(fJson)) { try { const old = JSON.parse(fs.readFileSync(fJson, "utf8")); state.stocks = old.stocks || {}; state.alerts = old.alerts || []; state.market = old.market || {}; } catch { /* 重建 */ } }
refreshDaily(CODES);
const stats = Object.fromEntries(CODES.map((c) => [c, stockStats(c)]));
const seen = new Set(state.alerts.map((a) => a.key));
const alert = (key, msg) => { if (seen.has(key)) return; seen.add(key); const a = { t: new Date().toTimeString().slice(0, 8), key, msg }; state.alerts.push(a); console.log(`[${a.t}] ⚠ ${msg}`); };
let slowAt = 0, idxAt = 0;

async function tick() {
    const now = Date.now();
    if (now - idxAt >= 60_000) {   // ① 指数: 每分钟 1 次(暂未进共享缓存, 见文件头 TODO)
        idxAt = now;
        try {
            const idx = await indexes();
            for (const x of idx) {
                const prev = (state.market.indexes || []).find((y) => y.sym === x.sym);
                if (prev && Math.sign(prev.pct) !== Math.sign(x.pct) && Math.abs(x.pct) >= 0.1) alert(`idx-${x.sym}-${x.pct > 0 ? "红" : "绿"}-${hm()}`, `${x.name}翻${x.pct > 0 ? "红" : "绿"} ${x.pct}%`);
            }
            state.market.indexes = idx;
        } catch (e) { state.market.indexErr = e.message; }
    }
    if (now - (state.futAt || 0) > 300_000) { state.futAt = now; state.market.futures = await futuresMd(); }
    if (now - slowAt > 60_000) {   // ② paper 线市场扫描 + 链共识(只读文件, 零请求)
        slowAt = now;
        state.market.scan = paperScan();
        state.videos = todayVideos();
        if (now - consensusAt > 900_000) { state.consensus = chainConsensus(); consensusAt = now; }
    }
    // ③ 个股
    const snaps = await snapMany([...new Set([...CODES, ...RELATED.map((r) => r.code)])], 0);
    state.related = RELATED.map((r) => { const q = snaps[r.code]; return { ...r, last: q?.last, pct: q?.pct, high: q?.high, low: q?.low, prevClose: q?.prevClose }; });
    const el = elapsed();
    for (const code of CODES) {
        const s = snaps[code], st = stats[code];
        if (!s || s.error || !(s.last > 0)) continue;
        const o = state.stocks[code] || (state.stocks[code] = { bars: {} });
        const t = (s.qtTime || "").slice(8, 12) || String(hm()).padStart(4, "0"), key = t.slice(0, 2) + ":" + t.slice(2, 4);
        const b = o.bars[key] || (o.bars[key] = { o: s.last, h: s.last, l: s.last, c: s.last, v0: s.vol });
        b.h = Math.max(b.h, s.last); b.l = Math.min(b.l, s.last); b.c = s.last; b.v1 = s.vol;
        // 10/16 晚: 腾讯 qt 成交量单位 主板/创业板/ETF=手(100), 科创板=股(1), 转债=手(10 张) → 原式一律 ×100 使科创板均价小 100 倍、转债小 10 倍
        const volSh = s.vol > 0 ? s.vol * AR.volumeUnit("tencent_qt", code) : 0;   // 股/份/张
        const vwap = volSh > 0 && s.amt > 0 ? +(s.amt / volSh).toFixed(AR.priceDecimals(code)) : null;
        const pace = el > 0 && st?.prevVol ? r2(volSh / AR.volumeUnit("em", code) / (st.prevVol * el / 240)) : null;   // 日线归档 v=手(100 股/10 张)
        const idxUp = (state.market.indexes || []).filter((x) => x.pct > 0.3).length, idxDn = (state.market.indexes || []).filter((x) => x.pct < -0.3).length;
        const atHigh = s.last >= s.high - 0.02, atLow = s.last <= s.low + 0.02;
        let regime = "震荡";
        if (atHigh && vwap && s.last > vwap && ((pace || 0) >= 1.8 || idxUp >= 3)) regime = "趋势上涨";
        else if (atLow && vwap && s.last < vwap && ((pace || 0) >= 1.8 || idxDn >= 3)) regime = "趋势下跌";
        const nm = s.name;
        if (o.regime && regime !== o.regime) alert(`${code}-rg-${regime}-${key}`, `${nm} 行情类型 ${o.regime}→${regime}(${s.last}, 均价 ${vwap}, 量能 ${pace} 倍)`);
        if (st && s.high > st.prevHigh) alert(`${code}-brkH`, `${nm} 突破昨高 ${st.prevHigh} → 卖档上移/末档改跟随`);
        if (st && s.low < st.prevLow) alert(`${code}-brkL`, `${nm} 跌破昨低 ${st.prevLow} → 接回档下移`);
        if (o.lastHigh && s.high > o.lastHigh + 0.001) alert(`${code}-nh-${s.high}`, `${nm} 日内新高 ${s.high}`);
        const vx = vwapCross(o, s.last, vwap);
        if (vx) alert(`${code}-vw-${key}`, `${nm} ${vx === "上" ? "站回" : "跌破"}均价 ${vwap}(偏离≥${VW_BAND * 100}%, 同向 ${VW_COOL_MIN} 分钟内不重报)`);
        if ((pace || 0) >= 2) alert(`${code}-pace2`, `${nm} 量能 ${pace} 倍(昨日同进度 2 倍+)`);
        Object.assign(o, { regime, lastHigh: s.high,   // vwapSide 由 vwapCross 维护(滞回)
            quote: { name: nm, last: s.last, prevClose: s.prevClose, open: s.open, high: s.high, low: s.low, pct: s.pct, vol: s.vol, vwap, pace, src: s.src } });
    }
    state.updated = new Date().toTimeString().slice(0, 8);
    const tmp = fJson + ".tmp"; fs.writeFileSync(tmp, JSON.stringify(state)); fs.renameSync(tmp, fJson);
    fs.writeFileSync(fMd, render() + "\n");
}

function render() {
    const m = state.market, L = [`# 盘中盯盘 ${day} 更新 ${state.updated}`, ""];
    // 10/14: 顶部结构位表(挂单「快版 30 秒」直接读, 不再现算)
    L.push("## ⓪ 结构位(日线截止前一交易日)", "| 股票 | 日线截止 | 昨高/昨低 | 前5日高/低 | " + MA_N.map((n) => `MA${n}`).join(" | ") + " | 振幅中位/P75 | 开→高 中位/P75 | 开→低 中位/P25 |",
        "|" + "---|".repeat(7 + MA_N.length));
    for (const code of CODES) {
        const st = stats[code], nm = state.stocks[code]?.quote?.name || code;
        if (!st) { L.push(`| ${nm} | 无日线归档 |||||||||||| `); continue; }
        L.push(`| ${nm} ${code} | ${st.lastDay} | ${st.prevHigh}/${st.prevLow} | ${st.hi5}/${st.lo5} | ${MA_N.map((n) => st.ma[n]).join(" | ")} | ${st.amp50}%/${st.amp75}% | +${st.oh50}%/+${st.oh75}% | ${st.ol50}%/${st.ol25}% |`);
    }
    // 10/18 晚: 三态 / 箱体 / EMA144·169 / 风险止损(indicators_db.py 每晚全市场快照, 读前一交易日那份)
    const IND = indicatorsPrev();
    const indRows = CODES.map((c) => [c, IND[c]]).filter(([, x]) => x);
    if (indRows.length) {
        L.push("", "三态(前一交易日收盘; 区间=箱体沿高抛低吸, 上涨趋势别反T, 下跌趋势别连续接回, 无规则降档): "
            + indRows.map(([c, x]) => `${state.stocks[c]?.quote?.name || c} **${x.regime}** 箱体 ${x.box_lo ?? "?"}~${x.box_hi ?? "?"}(位置 ${x.box_pos ?? "?"}) EMA144 ${x.ema144} / EMA169 ${x.ema169} 止损候选 ${Object.entries(x.stops || {}).map(([k, v]) => `${k} ${v}`).join("/") || "—"}`).join(" | "));
    }
    L.push("", "## ① 大盘");
    L.push((m.indexes || []).map((x) => `${x.name} ${x.last}(${x.pct}%, 额${x.amtYi}亿)`).join(" | ") || `指数失败 ${m.indexErr || ""}`);
    // 11/9 晚: 昨日大盘日内形态（regime_intraday.json 数据底座；signals / 自选 / 盯盘共用同一份）
    try {
        const ri = JSON.parse(fs.readFileSync(path.join(ROOT, "downloads", "market", "regime", "regime_intraday.json"), "utf8"));
        const pdays = Object.keys(ri).filter((d) => d < day).sort();
        const pd = pdays[pdays.length - 1];
        if (pd && ri[pd]?.market_tag) {
            const r = ri[pd];
            L.push(`昨日(${pd})大盘形态: **${r.market_tag}**${r.分水岭 ? ` 分水岭 ${r.分水岭}` : ""} | 上证 ${r.上证?.tag || "-"} / 深成 ${r.深成?.tag || "-"} / 创业板 ${r.创业板?.tag || "-"}`);
        }
    } catch { /* 数据还没有就算了，不拖垮盯盘 */ }
    if (m.futures) L.push("", "期货: " + m.futures.split(String.fromCharCode(10)).join(String.fromCharCode(10) + "  "));
    if (hm() >= 915) {   // 10/18 用户定: 竞价过程给实盘用(9:15~9:20 可撤 / 9:20~9:25 不可撤 / 9:25 撮合; 9:25~9:30 想挂单就看这节)
        L.push("", "## ⓐ 集合竞价(持仓/关注票 + 名单里 9:20 后抬价/压价最多)", auctionMd(loadAuction(day), CODES, { top: 3 }));
    }
    L.push("", "## ② 方向");
    L.push(m.scan ? `(paper 线 ${m.scan.slot} 时段 scan.mjs)\n${m.scan.md}` : "(paper 当日 facts 尚无)");
    const c = state.consensus;
    L.push(`链 02 共识(各链最新时段, 盘中子链会覆盖盘前版): 市况 ${Object.entries(c.states).map(([k, v]) => `${k}${v}`).join("/")} | 方向 ${c.directions.map(([k, v]) => `${k}×${v}`).join(" ")}`);
    L.push("", "## ③ 个股");
    for (const code of CODES) {
        const o = state.stocks[code], st = stats[code];
        if (!o?.quote) continue;
        const q = o.quote, keys = Object.keys(o.bars).sort().slice(-12);
        L.push(`**${q.name}(${code})** ${q.last}(${q.pct}%) 开 ${q.open} 高 ${q.high} 低 ${q.low} | 均价 ${q.vwap} | 量能 ${q.pace} 倍 | **类型: ${o.regime}**`);
        if (st) L.push(`  股性30日: 振幅中位 ${st.amp50}% P75 ${st.amp75}% | 开→高 中位 +${st.oh50}% P75 +${st.oh75}% | 开→低 中位 ${st.ol50}% P25 ${st.ol25}% | 昨高 ${st.prevHigh} 昨低 ${st.prevLow}`);
        L.push(`  近 12 分钟: ${keys.map((k) => { const x = o.bars[k]; return `${k} ${x.c}(${x.v1 && x.v0 ? x.v1 - x.v0 : "?"}手)`; }).join(" | ")}`);
    }
    if ((state.related || []).length) {   // 10/15 用户令: 持仓票的关联妖股(同行业/同概念/统计同向/跷跷板), 自动挑, 不写死
        L.push("", `## 关联妖股(related_yao.mjs ${state.related[0].asof} 挑; 看它们涨停/炸板/跌停时持仓票怎么反应)`);
        for (const r of state.related) {
            const [lu, ld] = r.prevClose ? AR.limitPrices(r.code, undefined, r.prevClose, { name: r.name ?? null }) : [null, null];   // 10/16 晚: 20cm/30cm/ST 按真实板限
            const lim = lu !== null ? (r.last >= lu - r.prevClose * 0.005 ? " 🔺近涨停" : r.last <= ld + r.prevClose * 0.005 ? " 🔻近跌停" : "") : "";
            L.push(`- [${r.kind}] ${r.name}(${r.code}) ${r.last ?? "?"}(${r.pct ?? "?"}%)${lim} | 近 20 日最高 ${r.maxLb} 板/涨停 ${r.ztDays} 天 | 共享: ${(r.shared || []).slice(0, 3).join("/") || "-"} | 与持仓 20 日相关 ${r.corr ?? "样本不足"}`);
        }
    }
    L.push("", "## 今日 UP 视频(转写已出、尚未进 md 的盘中稿; 挂单前要读全文)");
    L.push(...((state.videos || []).length ? state.videos.map((v) => `- **${v.who}** ${v.path}\n  > ${v.head}…`) : ["(暂无)"]));
    L.push("", "## 信号(最近 10 条)", ...state.alerts.slice(-10).map((a) => `- ${a.t} ${a.msg}`));
    return L.join("\n");
}

if (process.argv.includes("--once")) { await tick(); console.log(render()); process.exit(0); }
// 10/14: 自动启动保护——非交易日(当天 md 不存在)退出; 同日已有实例在跑则退出(锁=pid)
{
    const [y, mo] = day.split("-"), md = path.join(ROOT, "md", `${y}S${Math.ceil(+mo / 3)}`, `${day}.md`);
    if (!fs.existsSync(md)) { console.log(`${day} 非交易日(无当天 md), 退出`); process.exit(0); }
    const lock = path.join(OUT, `${day}.lock`);
    if (fs.existsSync(lock)) {
        const pid = +fs.readFileSync(lock, "utf8");
        try { process.kill(pid, 0); console.log(`今天已有盯盘在跑(pid ${pid}), 退出`); process.exit(0); } catch { /* 旧锁, 进程已死 */ }
    }
    fs.writeFileSync(lock, String(process.pid));
}
console.log(`live_watch 持仓/关注 ${CODES.join(",")} 每 ${EVERY / 1000}s → ${fMd}`);
while (hm() < UNTIL) {
    const h = hm();
    if ((h >= 915 && h < 1131) || (h >= 1259 && h <= 1500)) {
        try { await tick(); } catch (e) { console.log(`tick 失败: ${e.message}`); }
    }
    await sleep(EVERY);
}
console.log("收盘, 退出");
