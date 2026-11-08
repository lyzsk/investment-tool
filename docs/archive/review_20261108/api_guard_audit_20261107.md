# 外网 API 防封统一（2026-11-07）

## 统一入口

- Python：`scripts/utils/lib/req_guard.py` 的 `gfetch/gcall`
- Node：`scripts/utils/lib/req_guard.mjs`
- 配置：`scripts/utils/lib/req_guard_sources.json`
- 共享状态：`downloads/_guard/`（跨进程/跨语言）

能力：按域名的请求间隔+抖动、滑动窗口、日预算、失败分类、连败熔断、封禁特征立即熔断、冷却后探测解除。

## 源

| 源 | 主要主机 | 历史依据/配置 |
|---|---|---|
| 东财 | push2/push2his/push2ex/datacenter/emweb | push2 约25次/5min封；clist 单独熔断 |
| 腾讯 | qt.gtimg.cn / web.ifzq.gtimg.cn | ifzq 高频501；qt 实盘主源 |
| 新浪 | hq.sinajs.cn / vip.stock.finance.sina.com.cn 等 | 06年以后主日线源；不高频压测 |
| 财联社 | x-quote.cls.cn / api3.cls.cn / www.cls.cn | 行情池、早报、网页分开熔断 |
| 同花顺 | capital.hexin.cn / tzzb.10jqka.com.cn | 10/14 曾封 IP 6h；banBody 命中冷360min |
| B站 | api/search/www + bilivideo CDN | 412/连败分开；CDN 403 不当然算封 |
| **通达信** | pytdx TCP（hq/exhq 多服务器） | `tdx_guard.py` 包 connect/get_*；间隔/连败/日预算进同一 downloads/_guard；None 计断线连败、空结果不熔断 |

## 11/7 新接入的裸请求

`collect_sector_flow`、`collect_mood`、`collect_panel`、`collect_book`、`collect_global`、
`noon_expand_pool`、`premarket_global`、`backfill_global_daily`、`chain_steps`、`run_chain`、
`paperline/vendor/exec_base`、盯盘提醒脚本、`mentor_scope`、`backfill_fill_gaps`；
Node 侧另接 `backfill_taoge_index`、`fetch_wechat`、`pool_merge`，并新增 wechat/tencent_smartbox 的保守源配置。

## 备源

- 板块资金流：东财 clist → 新浪 MoneyFlow（净流入口径不同，明确标源）；
- 涨停/情绪：财联社 x-quote → 东财 push2ex；
- 榜单扩池：东财 clist → 新浪全A涨幅榜；
- K线：东财/腾讯/新浪按现有注册表切换。

## 审计边界

静态扫描后剩余的 Python `urlopen/requests` 命中均为 localhost、内部 Java、Ollama 或本地工具调用，不是外网行情请求。
Node 剩余原生 fetch 为 `fetch_tzzb.mjs`（已有同花顺 6h 专用熔断/日预算，不能绕过）和浏览器本地 CDP/probe。
不能把“扫描通过”当成永不被封；每日 `daily_health.py` 继续看 req_guard 熔断和当日计数。
