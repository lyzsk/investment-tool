#!/usr/bin/env bash
# coldstart_chain.sh — 2026-10-07 一次性编排(v2: B 段后加 B站风控冷却闸)
# v1 跑况: A 完成(4 换窗账本重灌, 星见野 246 天); B(32B 初稿)跑了一半被杀(幂等, 本版续);
#         06:24 实测 view API 被风控(BFS ~300 请求打软 IP) → C 前必须等冷却。
# 阶段: B' 32B 初稿续跑(GPU) → GATE view API 健康闸(不通则 10min 冷却重试, 最多 4h)
#       → C/D qushitiange+lubenyuan --stage download 15 条 → E 两 UP llm-batch → PAUSE 重建。
# 结尾必须保留 "=== 总账" echo(expand8_follower 在等这个标记)。
set -x
cd /c/Users/admin/dev/investment-tool
PY=scripts/.venv/Scripts/python.exe
export PATH="$PATH:/c/Users/admin/AppData/Local/Programs/Ollama"
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
rm -f scripts/backfill_taoge/PAUSE

echo "=== [B] 32B 推测初稿批跑(续, 幂等) $(date) ==="
$PY -X utf8 scripts/tzzb/llm_batch_tzzb.py || echo "LLM_BATCH_TZZB_FAIL"
ollama stop qwen3:32b 2>/dev/null

echo "=== [GATE] B站 view API 风控冷却闸 $(date) ==="
PROBE=BV16Ga361EP1
ok=0
for i in $(seq 1 24); do
  r=$(curl -s -m 15 -A "$UA" "https://api.bilibili.com/x/web-interface/view?bvid=$PROBE" 2>/dev/null | head -c 200)
  if [[ "$r" == \{* ]] && echo "$r" | grep -q '"code":0'; then ok=1; echo "view API 通了 (第 $i 试, $date)"; break; fi
  echo "仍风控/未通, 冷却 10min (第 $i/24 试)"; sleep 600
done
if [ "$ok" != 1 ]; then echo "GATE_FAIL: 4h 未恢复, 跳过 C/D 保 E"; fi

if [ "$ok" = 1 ]; then
  echo "=== [C] qushitiange 倒序15视频 $(date) ==="
  $PY -X utf8 scripts/backfill_taoge/backfill_taoge.py --up qushitiange --stage download --max 15 --desc --ignore-window || echo "QSTG_FAIL"
  echo "=== [D] lubenyuan 倒序15视频 $(date) ==="
  $PY -X utf8 scripts/backfill_taoge/backfill_taoge.py --up lubenyuan --stage download --max 15 --desc --ignore-window || echo "LBY_FAIL"
fi

echo "=== [E] 两 UP llm-batch(md+distill) $(date) ==="
$PY -X utf8 scripts/backfill_taoge/backfill_taoge.py --up qushitiange --llm-batch || echo "QSTG_LLM_FAIL"
$PY -X utf8 scripts/backfill_taoge/backfill_taoge.py --up lubenyuan --llm-batch || echo "LBY_LLM_FAIL"

echo "paused-coldstart-20261007 链跑完自动重建" > scripts/backfill_taoge/PAUSE
echo "=== 总账 $(date) ==="
ls results/bilibili/1372241958 2>/dev/null | wc -l
ls results/bilibili/550494308 2>/dev/null | wc -l
echo "DONE $(date)"
