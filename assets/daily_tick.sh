#!/usr/bin/env bash
# 每日自动打点：查数据到没到 → 到了就跑 D08 → 写站会一行 → 体检 → 提交推送。
# 由 launchd 定时调用，也可以手动跑。它只做「有明确规则」的事，不写判断类文档。
#
# 用法：
#   bash assets/daily_tick.sh                 # 今天，有变化就提交，不推送
#   bash assets/daily_tick.sh --push          # 有变化就提交并推送
#   bash assets/daily_tick.sh --as-of 2026-12-16   # 演练某天
#   bash assets/daily_tick.sh --real-dir /tmp/x --dry
#
# 退出码：0 正常（包括「数据没到」）；1 跑流水线失败；2 环境问题。

set -u
cd "$(dirname "$0")/.." || exit 2

PY="${PY:-/Users/tom/.workbuddy/binaries/python/versions/3.13.12/bin/python3}"
XB="${XB:-/tmp/xlsxenv/bin/python}"
REAL="docs/diag/_real"
AS_OF="$(date +%Y-%m-%d)"
PUSH=0
DRY=0

while [ $# -gt 0 ]; do
  case "$1" in
    --push) PUSH=1; shift ;;
    --dry) DRY=1; shift ;;
    --as-of) AS_OF="$2"; shift 2 ;;
    --real-dir) REAL="$2"; shift 2 ;;
    --py) PY="$2"; shift 2 ;;
    *) echo "[错] 不认的参数：$1"; exit 2 ;;
  esac
done

LOG_DIR="docs/automation"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/${AS_OF}.log"
STANDBY="docs/standups/${AS_OF}.md"

say() { echo "$@" | tee -a "$LOG"; }

say "== daily_tick $AS_OF（$(date '+%H:%M')）=="

main=$(ls "$REAL"/A_采样_主表.csv "$REAL"/A_采样_主表.xlsx 2>/dev/null | head -1)
rework=$(ls "$REAL"/A_返工明细.csv "$REAL"/A_返工明细.xlsx 2>/dev/null | head -1)

if [ -z "$main" ] || [ -z "$rework" ]; then
  say "[状态] 未回收：$REAL 里没有主表或明细"

  # 站会里一天只记一次，不重复刷屏
  if ! grep -q "自动打点：未回收" "$STANDBY" 2>/dev/null; then
    if [ -f "$STANDBY" ]; then
      printf '\n> 自动打点：未回收（%s 检查，`_real/` 无主表或明细）。按「回收检查单」第四条路走，不延期。\n' \
        "$(date '+%H:%M')" >> "$STANDBY"
    else
      printf '# 站会纪要 %s（自动打点）\n\n> 自动打点：未回收（%s 检查，`_real/` 无主表或明细）。按「回收检查单」第四条路走，不延期。\n' \
        "$AS_OF" "$(date '+%H:%M')" > "$STANDBY"
    fi
    say "[动作] 站会记一行：未回收"
  else
    say "[动作] 站会已记过，不重复"
  fi
  CHANGED=1
else
  say "[状态] 数据到了：$(basename "$main") + $(basename "$rework")"
  out="$(bash assets/d08_pipeline.sh 2>&1)"
  rc=$?
  echo "$out" | tail -40 | tee -a "$LOG"
  if [ $rc -ne 0 ]; then
    say "[失败] 流水线退出 $rc，不写基线表。看上面的报错。"
    exit 1
  fi
  if [ $DRY -eq 0 ]; then
    "$XB" docs/diag/_sandbox/fill_baseline.py /tmp/d08_回填.csv \
      --out "assets/基线表_真数据_${AS_OF}.xlsx" 2>&1 | tail -6 | tee -a "$LOG"
    say "[产出] assets/基线表_真数据_${AS_OF}.xlsx（要在 Excel/Numbers 里重算公式再核 N2–N11）"
  fi
  CHANGED=1
fi

say ""
say "== 体检 =="
"$PY" assets/g0_precheck.py 2>&1 | grep -E "^\[(红|结论)\]" | tee -a "$LOG"

if [ $DRY -eq 1 ]; then
  say "[dry] 不提交"
  exit 0
fi

if [ -z "$(git status --porcelain)" ]; then
  say "[动作] 无改动，不提交"
  exit 0
fi

git add -A
git commit -q -m "自动打点 $AS_OF：$( [ -n "${main:-}" ] && echo '数据到了，跑完 D08' || echo '未回收，记一行' )

🤖 Generated with Codebuff
Co-Authored-By: Codebuff <noreply@codebuff.com>"
say "[动作] 已提交 $(git rev-parse --short HEAD)"

if [ $PUSH -eq 1 ]; then
  git push -q origin main && say "[动作] 已推送 origin/main"
fi
exit 0
