#!/usr/bin/env bash
# FabGate 发板闸 · 端到端演示脚本（仓库内已提交样例，离线可跑）
# 用法：bash scripts/demo.sh [输出目录，默认 /tmp/fabgate-demo]
set -uo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-/tmp/fabgate-demo}"
mkdir -p "$OUT"
FG=(python3 -m fab_equivalence)

section() {
  printf '\n=== %s ===\n' "$1"
  # 录制时可设 FABGATE_DEMO_PAUSE=1，每步开始前等待回车
  if [ "${FABGATE_DEMO_PAUSE:-0}" = "1" ] && [ -t 0 ]; then
    read -r -p "  [按回车执行] " _ || true
  fi
}

section "1/6 生产包自洽核验（555 板：层、装配位号、旋转基准、钻孔对位）"
"${FG[@]}" probe-package examples/breath555/Breath555-Gerber.zip \
  --pnp examples/breath555/Breath555-PnP.csv \
  --bom examples/breath555/Breath555-BOM.xlsx \
  --project examples/breath555/project/Breath555.eprj3 \
  --output "$OUT/package.json" --require-clean

section "2/6 真实工程负对照（pad-only 导出应被拦截，退出码 1）"
"${FG[@]}" check-equivalence examples/breath555/Breath555-Gerber.zip \
  --project examples/breath555/project/Breath555.eprj3 \
  --cpl examples/breath555/Breath555-PnP.csv \
  --output "$OUT/negative.json" --require-clean
echo "exit_code=$? (expected 1)"

section "3/6 差异定位（185 条差异 → 根因簇 + SVG 局部视图）"
"${FG[@]}" localize examples/breath555/Breath555-Gerber.zip \
  --report "$OUT/negative.json" --output-dir "$OUT/views" \
  --output "$OUT/localization.json" | head -5

section "4/6 完整布线真实工程正对照（应判等价，退出码 0）"
"${FG[@]}" check-equivalence examples/routed-positive/FabGateRouted-Gerber.zip \
  --project "examples/routed-positive/project/FabGate Routed.eprj3" \
  --cpl examples/routed-positive/FabGateRouted-PnP.csv \
  --output "$OUT/positive.json" --require-clean
echo "exit_code=$? (expected 0)"

section "5/6 正对照删一段走线（应检出开路并拦截，退出码 1）"
"${FG[@]}" check-equivalence examples/routed-positive/FabGateRouted-Gerber-cut.zip \
  --project "examples/routed-positive/project/FabGate Routed.eprj3" \
  --cpl examples/routed-positive/FabGateRouted-PnP.csv \
  --output "$OUT/cut.json" --require-clean
echo "exit_code=$? (expected 1)"

section "6/6 解释层（同一任务同一提示；无凭据时如实跳过，不参与判定）"
"${FG[@]}" explain "$OUT/negative.json" --localization "$OUT/localization.json" \
  --output "$OUT/explain.json"
echo "explain report: $OUT/explain.json"
