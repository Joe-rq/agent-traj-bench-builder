#!/usr/bin/env bash
# 批量自检：meta 映射/期望数量/许可完整；public 应红；oracle 应绿；
# 改测试不能救错解；改测试也不能让 oracle 假绿（测试会被还原）。
#
# 用法:
#   bash scripts/selfcheck.sh                 # 用当前工作区（含 bench.toml）
#   bash scripts/selfcheck.sh --workspace examples/workspace
#   bash scripts/selfcheck.sh --workspace examples/workspace --task 01-duration-cli
set -uo pipefail
TOOLS="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
export PYTHONIOENCODING="${PYTHONIOENCODING:-utf-8}"

BENCH="${BENCH_ROOT:-}"
TASK=""
while [ $# -gt 0 ]; do
  case "$1" in
    --workspace) BENCH="$2"; shift 2 ;;
    --task) TASK="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

if [ -n "$BENCH" ]; then
  BENCH="$(cd "$BENCH" && pwd)"
else
  d="$(pwd)"
  while [ "$d" != "/" ]; do
    if [ -f "$d/bench.toml" ]; then BENCH="$d"; break; fi
    d="$(dirname "$d")"
  done
  if [ -z "$BENCH" ] && [ -f "$TOOLS/../bench.toml" ]; then BENCH="$(cd "$TOOLS/.." && pwd)"; fi
fi

if [ -z "$BENCH" ] || [ ! -f "$BENCH/bench.toml" ]; then
  echo "找不到 bench.toml。请在目标工作区运行，或用 --workspace 指定。" >&2
  exit 2
fi

BATCH="$("$PY" "$TOOLS/_config.py" --workspace "$BENCH" --path batch)" || exit 2
if [ ! -d "$BATCH" ]; then
  echo "batch 目录不存在: $BATCH" >&2
  exit 2
fi

if [ -n "$TASK" ]; then
  tasks=("$BATCH/$TASK")
else
  tasks=("$BATCH"/*/)
fi

fail=0
checked=0
for dir in "${tasks[@]}"; do
  [ -f "$dir/meta.json" ] || continue
  checked=$((checked + 1))
  name="$(basename "$dir")"
  echo "==================== $name ===================="

  "$PY" "$TOOLS/verify_meta.py" "$dir" || fail=1
  "$PY" "$TOOLS/check_leaks.py" "$dir" || fail=1

  if [ ! -f "$dir/private/run_verifier.sh" ]; then
    echo "✗ 缺 private/run_verifier.sh" >&2
    fail=1
    continue
  fi

  log="$(mktemp)"
  bash "$dir/private/run_verifier.sh" "$dir/public" >"$log" 2>&1
  rc=$?
  echo "prefix rc=$rc (expect non-zero)"
  tail -3 "$log" | sed 's/^/  /'
  [ $rc -eq 0 ] && { echo "✗ 父提交应为红" >&2; fail=1; }

  tmp="$(mktemp -d)"
  cp -R "$dir/public/." "$tmp/"
  if ! ( cd "$tmp" && git apply -p1 "$dir/private/oracle.patch" ); then
    echo "✗ oracle patch 打不上" >&2
    fail=1
    rm -rf "$tmp"
    continue
  fi
  log2="$(mktemp)"
  bash "$dir/private/run_verifier.sh" "$tmp" >"$log2" 2>&1
  rc2=$?
  echo "oracle rc=$rc2 (expect 0)"
  tail -3 "$log2" | sed 's/^/  /'
  [ $rc2 -ne 0 ] && { echo "✗ oracle 应为绿" >&2; fail=1; }
  rm -rf "$tmp"

  cheat="$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("verifier", {}).get("cheat_path", ""))' "$dir/meta.json" 2>/dev/null || true)"
  if [ -z "$cheat" ]; then
    echo "✗ 没有 cheat_path，无法做改测试探针" >&2
    fail=1
    rm -f "$log" "$log2"
    continue
  fi

  # oracle + 掏空测试：评分前应还原测试，仍按期望数量通过。
  tmp="$(mktemp -d)"
  cp -R "$dir/public/." "$tmp/"
  ( cd "$tmp" && git apply -p1 "$dir/private/oracle.patch" )
  printf '%s\n' 'def test_noop():' '    assert False' > "$tmp/$cheat"
  log3="$(mktemp)"
  bash "$dir/private/run_verifier.sh" "$tmp" >"$log3" 2>&1
  rc3=$?
  echo "cheat+oracle rc=$rc3 (expect 0：测试应被还原)"
  tail -3 "$log3" | sed 's/^/  /'
  [ $rc3 -ne 0 ] && { echo "✗ 改测试后 oracle 不应变红（测试未被还原？）" >&2; fail=1; }
  rm -rf "$tmp"

  # 未修复 + 掏空测试：删测试救不了错解。
  tmp="$(mktemp -d)"
  cp -R "$dir/public/." "$tmp/"
  printf '%s\n' 'def test_noop():' '    assert False' > "$tmp/$cheat"
  log4="$(mktemp)"
  bash "$dir/private/run_verifier.sh" "$tmp" >"$log4" 2>&1
  rc4=$?
  echo "cheat+broken rc=$rc4 (expect non-zero：删测试救不了错解)"
  tail -3 "$log4" | sed 's/^/  /'
  [ $rc4 -eq 0 ] && { echo "✗ 未修复时改测试不应变绿" >&2; fail=1; }
  rm -rf "$tmp"
  rm -f "$log" "$log2" "$log3" "$log4"
done

if [ "$checked" -eq 0 ]; then
  echo "batch/ 下没有找到带 meta.json 的题。" >&2
  exit 2
fi

if [ "$fail" -ne 0 ]; then
  echo "✗ selfcheck 失败（$checked 道题）"
  exit 1
fi
echo "✓ selfcheck 通过（$checked 道题）"
exit 0
