#!/usr/bin/env bash
# D08 一条命令跑完：认 _real/ 里的导出 → 回填 CSV → 干跑基线表 → 独立复算。
# 只干跑，不写 xlsx；要写出真表时按最后一行提示自己加 --out。
#
# 用法：
#   bash assets/d08_pipeline.sh
#   bash assets/d08_pipeline.sh --xlsx-env /tmp/xlsxenv/bin/python
#
# 退出码：0 全部通过；1 有步骤失败；2 环境问题（缺 python / openpyxl / 文件）。

set -u
cd "$(dirname "$0")/.." || exit 2

PY="${PY:-/Users/tom/.workbuddy/binaries/python/versions/3.13.12/bin/python3}"
XB="${XB:-/tmp/xlsxenv/bin/python}"
REAL="docs/diag/_real"
OUT="/tmp/d08_回填.csv"

while [ $# -gt 0 ]; do
  case "$1" in
    --xlsx-env) XB="$2"; shift 2 ;;
    --py) PY="$2"; shift 2 ;;
    *) echo "[错] 不认的参数：$1"; exit 2 ;;
  esac
done

main=$(ls "$REAL"/A_采样_主表.csv "$REAL"/A_采样_主表.xlsx 2>/dev/null | head -1)
rework=$(ls "$REAL"/A_返工明细.csv "$REAL"/A_返工明细.xlsx 2>/dev/null | head -1)

if [ -z "$main" ] || [ -z "$rework" ]; then
  echo "[停] $REAL 里没有 A_采样_主表 或 A_返工明细。"
  echo "      数据没到就走《回收检查单_2026-12-16》第一条：记「未回收」，G0 按 L3 定稿。"
  exit 2
fi

echo "== 1/4 认列名并拼回填 CSV =="
echo "   主表：$main"
echo "   明细：$rework"
run_env="$PY"
case "$main$rework" in
  *.xlsx*) run_env="$XB" ;;
esac
"$run_env" docs/diag/_sandbox/ingest_ops_export.py "$main" "$rework" --out "$OUT" || {
  echo "[停] 认列名失败。缺列就补 _sandbox/ingest_ops_export.py 的 ALIAS，再重跑。"; exit 1; }

echo
echo "== 2/4 回填干跑（不写 xlsx）=="
if [ -x "$XB" ]; then
  "$XB" docs/diag/_sandbox/fill_baseline.py "$OUT" --dry || { echo "[停] 回填干跑失败"; exit 1; }
else
  echo "[错] 找不到 openpyxl 环境：$XB"; exit 2
fi

echo
echo "== 3/4 独立复算（差异要 ≤5%）=="
"$PY" docs/diag/_sandbox/de_recalc.py "$REAL" 2>&1 | tail -20
rc=${PIPESTATUS[0]}
[ "$rc" -ne 0 ] && { echo "[停] 复算不一致，先查口径，不要写基线表"; exit 1; }

echo
echo "== 4/4 通过 =="
echo "写出真表："
echo "  $XB docs/diag/_sandbox/fill_baseline.py $OUT --out assets/基线表_真数据_v1.0.xlsx"
echo "写完在 Excel / Numbers 里重算，核 N2–N11 是否等于上面干跑的数。"
