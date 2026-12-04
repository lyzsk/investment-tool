// kline.mjs — A股/指数 日线多源注册表(2026-10-05, 用户立法: 数据源 switch-case 快速切换)
// 快照层见 scripts/paperline/vendor/snapshot.mjs(5源); 日线层实测健康源=3 独立供应商:
//   东财(前复权,支持增量beg) → 腾讯ifzq(前复权,全量900根) → 新浪(不复权,仅兜底: 除权段价格失真,禁与前复权档混档)
// 实测淘汰(10/5): 网易163 chddata=502死, 雪球=匿名cookie 400016, 东财92镜像=空, 网易实时feed=空。
// 归档格式: <dir>/<code>.json = {code, adjusted, src, klines:[{d,o,c,h,l,v,a}]} 幂等按日期合并
// 导出: fetchDaily / archiveDaily / KLINE_SRCS —— gen_taoge_ic(A1 IC/IR) 与 A2 通用归档共用
// CLI: node scripts/services/market/quotes/kline.mjs --codes 002428,1.000001 [--src east] [--dir <d>] [--full]
import fs from "node:fs";
import path from "node:path";
import { gfetch } from "../../../utils/lib/req_guard.mjs";
import * as AR from "../../../utils/lib/a_rules.mjs";   // 10/16 晚: 成交量统一成"手"(股票/ETF 100 股、转债 10 张), 各源单位见 a_rules volumeUnit   // 10/15 统一请求层: 按域名记账/熔断/窗口(腾讯 ifzq ≤25 次/分), 熔断中的源直接抛错 → 注册表下一源

const UA = { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36", Referer: "https://quote.eastmoney.com/" };
// 10/14: 所有等待自带 ±25% 抖动(固定间隔=机器指纹, 反爬最容易认); 调用处不用改
const sleep = (ms) => new Promise((r) => setTimeout(r, ms * (0.75 + Math.random() * 0.5)));
const isIdx = (code) => code.includes(".");
const mktSym = (code) => isIdx(code) ? (code.startsWith("1.") ? "sh" + code.slice(2) : "sz" + code.slice(2))
    : (/^(60|68|11[0138]|5)/.test(code) ? "sh" : "sz") + code;
const secid = (code) => isIdx(code) ? code : (/^(60|68|11[0138]|5)/.test(code) ? "1." : "0.") + code;

// ---- 行情库源(10/15, TODO §3-B-3): 只读查 investment_market.kline_day + adjustment_factor(经 scripts/services/market/quotes/kline_db.py, pymysql 只 SELECT) ----
// 口径: 前复权=原价×F(当日)/F(最新)(等比, 与 sina-qfq 同; 东财/腾讯是等差, 早于最近除权日的老段差 ≤1%, 见 sinaQfqDaily 注释);
//   指数/无因子标的=原价; 量 股→手(÷100), 额=元; 价 2 位(ETF/转债 3 位)——与东财归档同格式。
// 新鲜度闸(不新鲜=抛错, fetchDaily 自动落到网络源, 输出格式不变):
//   ①该票末根日期 ≠ 库内交易日历最新日(上证指数末根)=缺数/停牌 → 走网络; ②工作日 09:30 后库内最新日 < 今天=今天的 K 线(盘中实时/收盘未入库)只有网络有 → 走网络
//   ③klt≠101(周/月/分钟)库里没有 → 走网络; ④请求起点早于库首根且库首根不是上市日(库只回补到 2018-07)=历史截断 → 走网络。--src db 强制只用库(排障); opt.noDb / 环境 KLINE_NO_DB=1 跳过本源。
import { spawnSync } from "node:child_process";
import { fileURLToPath as _f2p } from "node:url";
const _QDIR = path.dirname(_f2p(import.meta.url));
const _PY = path.resolve(_QDIR, "../../../.venv/Scripts/python.exe");
const dbSym = (code) => isIdx(code) ? mktSym(code) : (/^(8|4|920)/.test(code) ? "bj" + code : mktSym(code));
async function dbDaily(code, { beg = "19900101", klt = 101 } = {}) {
    if (+klt !== 101) throw new Error("db 只有日线");
    const sym = dbSym(code);
    const r = spawnSync(_PY, ["-X", "utf8", path.join(_QDIR, "kline_db.py"), sym, "--beg", beg], { encoding: "utf8", windowsHide: true, timeout: 30000 });
    if (r.status !== 0) throw new Error(`db 查询失败: ${(r.stderr || r.error?.message || "").trim().split("\n").pop()?.slice(0, 120)}`);
    const j = JSON.parse(r.stdout);
    const x = j.data?.[sym];
    if (!x?.bars?.length) throw new Error(`db 无 ${sym}`);
    const last = x.bars.at(-1)[0], first = x.firstDate || x.bars[0][0];   // first=该票在库里的最早一根(不受 beg 影响)
    // 库里多数票只有 2018-07 起的 8 年(深翻补全是 TODO B5): 请求更早且库首根不是上市首日 → 历史被截断, 走网络(全量档不能比网络短)
    const begD = `${beg.slice(0, 4)}-${beg.slice(4, 6)}-${beg.slice(6, 8)}`;
    if (begD < first && !(x.listDate && Date.parse(x.listDate) >= Date.parse(first) - 15 * 864e5) && process.env.KLINE_OFFLINE !== "1")   // 离线回放只要近段, 库史截断也收
        throw new Error(`db ${sym} 历史只从 ${first} 起(上市 ${x.listDate || "?"}), 请求自 ${begD} → 走网络`);
    if (last !== j.maxDate) throw new Error(`db ${sym} 末根 ${last} ≠ 库最新 ${j.maxDate}(缺数/停牌)`);
    const now = new Date(), wd = now.getDay(), hm = now.getHours() * 100 + now.getMinutes(), today = now.toLocaleDateString("sv-SE");
    if (wd >= 1 && wd <= 5 && hm >= 930 && j.maxDate < today && process.env.KLINE_OFFLINE !== "1") throw new Error(`db 最新 ${j.maxDate} < 今天 ${today}(盘中/未入库, 今日 K 线走网络)`);
    const fac = x.factors || [];
    const F = (d) => { let v = fac.length ? fac[0][1] : 1; for (const [dd, f] of fac) if (dd <= d) v = f; return v; };
    const fl = fac.length ? F(last) : 1;
    const dp = !isIdx(code) && /^(5|1[0-9])/.test(code) ? 1000 : 100;
    const adj = (p, d) => Math.round((fac.length ? p * F(d) / fl : p) * dp) / dp;
    return { bars: x.bars.map(([d, o, h, l, c, v, a]) => ({ d, o: adj(o, d), c: adj(c, d), h: adj(h, d), l: adj(l, d), v: Math.round(v / AR.volumeUnit("em", code)), a })),   // 库内 股/张 → 手(转债 10 张/手; 原一律 ÷100 使转债量小 10 倍)
        src: "db", adjusted: true };
}

// ---- 源实现: 统一返回 {bars:[{d,o,c,h,l,v,a}], src, adjusted} ----
async function eastDaily(code, { beg = "19900101", klt = 101 } = {}) {  // klt: 101日/102周/103月/60/30/15/5分(10/7 多周期立法: LLM 看图弱→机械算好喂)  // 主源: 支持增量(beg=归档末日)
    const url = `https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=${secid(code)}&klt=${klt}&fqt=1&beg=${beg}&end=20500101`
        + `&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57`;
    let lastErr;
    for (let a = 1; a <= 3; a++) {  // 防试错: 3 次退避(东财偶发 reset/限频, 10/5 实证)
        try {
            const r = await gfetch(url, { headers: UA });
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const j = JSON.parse(await r.text());
            const kl = j?.data?.klines;
            if (!kl?.length) throw new Error("空klines");
            return { bars: kl.map((s) => { const f = s.split(","); return { d: f[0], o: +f[1], c: +f[2], h: +f[3], l: +f[4], v: +f[5], a: +f[6] }; }), src: "east", adjusted: true };
        } catch (e) { lastErr = e; await sleep(800 * a); }
    }
    throw lastErr;
}
async function txDaily(code) {  // 兜底1: 腾讯 fqkline(qfq 前复权), 忽略 beg 全量 900 根
    const sym = mktSym(code);
    const r = await gfetch(`https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=${sym},day,,,900,qfq`, { headers: UA });
    if (!r.ok) throw new Error(`tx HTTP ${r.status}`);
    const j = JSON.parse(await r.text());
    const arr = j?.data?.[sym]?.qfqday || j?.data?.[sym]?.day;
    if (!arr?.length) throw new Error("tx 空");
    const vk = AR.volumeUnit("tencent_kline", code) / AR.volumeUnit("em", code);   // 10/16 晚: 腾讯日线科创板给股(其余给手) → 统一成手
    return { bars: arr.map((x) => ({ d: x[0], o: +x[1], c: +x[2], h: +x[3], l: +x[4], v: Math.round(+x[5] * vk), a: 0 })), src: "tencent", adjusted: true };
}
async function sinaDaily(code) {  // 兜底2: 新浪日K(不复权!) — 仅前两源全灭时用, 且禁与前复权档混档
    const sym = mktSym(code);
    const r = await gfetch(`https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_=/CN_MarketDataService.getKLineData?symbol=${sym}&scale=240&ma=no&datalen=1023`,
        { headers: { ...UA, Referer: "https://finance.sina.com.cn/" } });
    if (!r.ok) throw new Error(`sina HTTP ${r.status}`);
    const t = await r.text();
    const s0 = t.indexOf("["), s1 = t.lastIndexOf("]");  // 不猜 JSONP 包裹形状, 直接取首[到末]
    if (s0 < 0 || s1 <= s0) throw new Error("sina 空");
    const arr = JSON.parse(t.slice(s0, s1 + 1));
    if (!arr?.length) throw new Error("sina 空数组");
    return { bars: arr.map((x) => ({ d: x.day, o: +x.open, c: +x.close, h: +x.high, l: +x.low, v: +x.volume, a: 0 })), src: "sina", adjusted: false };
}
// 兜底1.5(10/12 凌晨加): 东财+腾讯同时封 IP 时(10/11-12 实况), 新浪不复权 × 新浪 hfq.js 复权因子现算前复权, 可与前复权档合并
// 口径: 等比前复权 = 原价 × F(当日)/F(最新); 东财/腾讯是等差(减分红), 10/12 实测 24 只近 250 根: 除权后的段逐根一致,
// 早于最近除权日的老段差 ≤1%(0.36 元@35 元)——指标层可忽略; 一次返回 1023 根, 合并后重叠段口径统一
// 只做股票日线: 指数无需复权直接用; ETF/转债新浪无累积因子 → 抛错回落到新浪不复权; 量: 新浪给股 → ÷100 与归档"手"对齐
async function sinaQfqDaily(code, { klt = 101 } = {}) {
    if (+klt !== 101) throw new Error("sina-qfq 只支持日线");
    const sym = mktSym(code);
    if (!isIdx(code) && /^(5|1[0-9])/.test(code)) throw new Error("sina-qfq 不支持 ETF/转债(无累积因子)");
    const raw = await sinaDaily(code);
    if (isIdx(code)) {   // 指数不复权; 量股→手、价 2 位, 与东财归档同口径(10/12 实测上证 10/09: 东财 535149921 手 vs 新浪 53514992100 股)
        const r2 = (p) => Math.round(p * 100) / 100;
        return { bars: raw.bars.map((b) => ({ d: b.d, o: r2(b.o), c: r2(b.c), h: r2(b.h), l: r2(b.l), v: Math.round(b.v / 100), a: 0 })),
            src: "sina-qfq", adjusted: true };
    }
    const fac = await sinaFactors(sym);
    const F = (d) => { let v = fac.length ? fac[0][1] : 1; for (const [x, f] of fac) if (x <= d) v = f; return v; };
    const fl = F(raw.bars.at(-1).d);
    const adj = (p, d) => Math.round(p * F(d) / fl * 100) / 100;
    return { bars: raw.bars.map((b) => ({ d: b.d, o: adj(b.o, b.d), c: adj(b.c, b.d), h: adj(b.h, b.d), l: adj(b.l, b.d), v: Math.round(b.v / 100), a: 0 })),
        src: "sina-qfq", adjusted: true };
}
// 新浪因子按天落盘缓存(downloads/quotes/factors/<sym>.json): 东财+腾讯同封时 15 条链会一起打新浪, 新浪又是收盘采集主源, 不能被封
async function sinaFactors(sym) {
    const dir = path.join("downloads", "quotes", "factors");
    const f = path.join(dir, sym + ".json");
    const today = new Date().toLocaleDateString("sv-SE");
    try {
        const c = JSON.parse(fs.readFileSync(f, "utf8"));
        if (c.day === today) return c.fac;
    } catch { /* 无缓存/坏缓存: 现拉 */ }
    const r = await gfetch(`https://finance.sina.com.cn/realstock/company/${sym}/hfq.js`, { headers: { ...UA, Referer: "https://finance.sina.com.cn/" } });
    if (!r.ok) throw new Error(`sina hfq HTTP ${r.status}`);
    const t = await r.text();
    const body = t.includes("/*") ? t.slice(0, t.indexOf("/*")) : t;
    const data = JSON.parse(body.slice(body.indexOf("{"), body.lastIndexOf("}") + 1)).data || [];
    if (data.some((x) => "u" in x)) throw new Error("sina hfq 非累积因子格式");
    const fac = data.map((x) => [x.d, +x.f]).filter(([, v]) => v > 0).sort((a, b) => (a[0] < b[0] ? -1 : 1));
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(f, JSON.stringify({ day: today, fac }));
    return fac;
}

// ---- 源注册表(顺序=fallback 顺序) ----
export const KLINE_SRCS = [
    { id: "db", label: "行情库kline_day(只读)×库内复权因子", adjusted: true, fn: dbDaily },   // 10/15: 库里齐就不走网络; 缺/不新鲜就抛错落到网络源
    { id: "east", label: "东财push2his", adjusted: true, fn: eastDaily },
    { id: "tencent", label: "腾讯ifzq", adjusted: true, fn: txDaily },
    { id: "sina-qfq", label: "新浪不复权×新浪因子", adjusted: true, fn: sinaQfqDaily },
    { id: "sina", label: "新浪不复权", adjusted: false, fn: async (code, opt) => { const r = await sinaDaily(code, opt);   // 10/16 晚: 新浪给股/张 → 手
        return { ...r, bars: r.bars.map((b) => ({ ...b, v: Math.round(b.v / AR.volumeUnit("em", code)) })) }; } },
];

export async function fetchDaily(code, opt = {}) {
    if (opt.src) {  // 强制单源: 不回落, 败=败(排障语义)
        const s = KLINE_SRCS.find((x) => x.id === opt.src);
        if (!s) throw new Error(`未知源 ${opt.src}(可用: ${KLINE_SRCS.map((x) => x.id).join("/")})`);
        return s.fn(code, opt);
    }
    let lastErr;
    // 10/15 KLINE_OFFLINE=1(as-of 历史回放在盘中跑时用): 只读行情库, 不落网络源(盘中禁打东财/腾讯/新浪); 库缺=抛错, 调用方按缺线处理
    //   库的"盘中今日未入库"闸同时放行——回放只要历史日 K, 不要今天的
    if (process.env.KLINE_OFFLINE === "1") return dbDaily(code, opt);
    for (const { id, fn } of KLINE_SRCS) {
        if (id === "db" && (opt.noDb || process.env.KLINE_NO_DB === "1")) continue;
        try { return await fn(code, opt); } catch (e) { lastErr = e; if (id !== "db") await sleep(300); }
    }
    throw lastErr;
}

// ---- 归档(幂等增量, 按日期去重合并; 复权口径不同拒混档) ----
export async function archiveDaily(codes, { dir = "downloads/quotes/daily", src, gapMs = 600, full = false, klt = 101 } = {}) {
    fs.mkdirSync(dir, { recursive: true });
    let ok = 0, inc = 0, fail = [], mixed = [];
    for (const code of [...new Set(codes)]) {
        const f = path.join(dir, code.replace(".", "_") + ".json");
        let old = null;
        if (fs.existsSync(f)) { try { old = JSON.parse(fs.readFileSync(f, "utf8")); } catch { old = null; } }
        try {
            const beg = !full && old?.klines?.length ? old.klines[old.klines.length - 1].d.replaceAll("-", "") : "19900101";
            let fresh = await fetchDaily(code, { src, beg, klt });
            if (old?.klines?.length && ((old.adjusted ?? true) !== fresh.adjusted)) {  // 老档无 adjusted 字段=前复权源写入, 视为 true
                mixed.push(`${code}:${old.adjusted ? "前复权档" : "不复权档"}拒混${fresh.src}`);
                continue;  // 不复权源不污染已有前复权档(收益计算会被除权段打歪)
            }
            // 10/18 健壮性 M6: 前复权增量只重取末尾几根, 期间若发生除权, 老 bar 还是旧复权基准 → 同一档里两套基准混用。
            //   新取的第一根与归档同日 bar 收盘差 >0.05% = 复权基准变了 → 整档重取(full)
            if (!full && fresh.adjusted && old?.klines?.length && fresh.bars.length) {
                const o0 = old.klines.find((x) => x.d === fresh.bars[0].d);
                if (o0 && o0.c > 0 && Math.abs(fresh.bars[0].c / o0.c - 1) > 0.0005) {
                    fresh = await fetchDaily(code, { src, beg: "19900101", klt });
                    old = null;
                    mixed.push(`${code}:复权基准变了→整档重取`);
                }
            }
            const map = new Map((!full && old?.klines || []).map((x) => [x.d, x]));
            // 10/28 凌晨: 盘中调用(snapshot.mjs / matcher)会把当天未收盘的 bar 当日线写进档(10/26 百洋股份收盘记成 09:36 现价 → 涨停价算错 → 假 S4 信号);
            //   15:05 前当天的 bar 一律不落档(收盘后 refresh_daily_cache 再补)
            const now = new Date(), today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
            const live = now.getHours() * 100 + now.getMinutes() < 1505;
            for (const x of fresh.bars) { if (live && x.d === today) continue; map.set(x.d, x); }
            const klines = [...map.values()].sort((a, b) => a.d.localeCompare(b.d));
            fs.writeFileSync(f, JSON.stringify({ code, adjusted: fresh.adjusted, src: fresh.src, klines }));
            old && !full ? inc++ : ok++;
        } catch (e) { fail.push(`${code}:${e.message}`); }
        await sleep(gapMs);
    }
    console.log(`日线归档: 新 ${ok} / 增量 ${inc} / 失败 ${fail.length}${fail.length ? " (" + fail.slice(0, 8).join(", ") + ")" : ""}${mixed.length ? " / 拒混档 " + mixed.length : ""} → ${dir}/`);
    return { ok, inc, fail, mixed };
}

// ---- CLI(仅直接执行时跑, 被 import 时跳过——gen_taoge_ic 等消费方只取函数) ----
import { pathToFileURL } from "node:url";
const isMain = process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
    const argv = process.argv.slice(2);
    const arg = (k) => { const i = argv.indexOf("--" + k); return i > -1 ? argv[i + 1] : null; };
    if (argv.includes("--from-corpus")) {
        // A2 批量回补: 扫全量 md 的（6位代码）去重 → 归档(增量幂等, 已档票秒过)
        const codes = new Set();
        for (const q of fs.readdirSync("md").filter((d) => /^\d{4}S\d$/.test(d)).sort()) {
            for (const f of fs.readdirSync(path.join("md", q)).filter((f) => f.endsWith(".md")).sort()) {
                for (const m of fs.readFileSync(path.join("md", q, f), "utf8").matchAll(/（(\d{6})）/g)) codes.add(m[1]);
            }
        }
        console.log(`corpus 去重 ${codes.size} 票, 增量归档开始(已档秒过, 新票~1s/只)`);
        const r = await archiveDaily([...codes], { src: arg("src") || undefined, dir: arg("dir") || undefined, full: argv.includes("--full") });
        console.log(`JSON:${JSON.stringify({ codes: codes.size, ok: r.ok, inc: r.inc, fail: r.fail.length })}`);
    } else if (argv.includes("--codes")) {
        const codes = arg("codes").split(",").map((s) => s.trim()).filter(Boolean);
        const kltd = arg("klt") || "101";  // 10/8 修: 原默认参写法 arg("klt","101") 恒 null → 不带 --klt 时误落 klt+null 目录
        const dirD = kltd === "101" ? undefined : "downloads/quotes/klt" + kltd;
        const r = await archiveDaily(codes, { src: arg("src") || undefined, dir: arg("dir") || dirD, full: argv.includes("--full"), klt: +kltd });
        console.log(`JSON:${JSON.stringify({ ok: r.ok, inc: r.inc, fail: r.fail.length })}`);
        if (r.fail.length && !r.ok && !r.inc) process.exit(2);
    } else {
        console.error("用法: --codes 002428,1.000001 [--src east|tencent|sina] [--dir <d>] [--full] | --from-corpus");
        process.exit(1);
    }
}