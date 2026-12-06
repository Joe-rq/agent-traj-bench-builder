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
VERIFIER_TIMEOUT="${VERIFIER_TIMEOUT:-900}"
SETUP_TIMEOUT="${SETUP_TIMEOUT:-900}"
run_verifier() {
  "$PY" "$TOOLS/run_with_timeout.py" "$VERIFIER_TIMEOUT" bash "$1/private/run_verifier.sh" "$2" > "$3" 2>&1
}
cleanup_setup() {
  if [ -n "${setup_ws:-}" ]; then
    rm -rf "$setup_ws" "$setup_log" "$setup_diff"
  fi
  setup_ws=""
  setup_log=""
  setup_diff=""
}

BENCH="${BENCH_ROOT:-}"
WORKSPACE_SET=0
TASK=""
while [ $# -gt 0 ]; do
  case "$1" in
    --workspace) BENCH="$2"; WORKSPACE_SET=1; shift 2 ;;
    --task) TASK="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

if [ "$WORKSPACE_SET" -eq 1 ] && [ -z "$BENCH" ]; then
  echo "--workspace 不能为空。" >&2
  exit 2
fi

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
  gate_fail=0
  setup_ws=""
  setup_log=""
  setup_diff=""
  base_ws="$dir/public"

  "$PY" "$TOOLS/verify_meta.py" "$dir" || gate_fail=1
  "$PY" "$TOOLS/check_leaks.py" "$dir" || gate_fail=1
  if [ "$gate_fail" -ne 0 ]; then
    echo "✗ 静态闸失败；跳过该题的动态探针（避免用非法 test_paths/cheat_path 执行 verifier）" >&2
    fail=1
    continue
  fi

  if [ ! -f "$dir/private/run_verifier.sh" ]; then
    echo "✗ 缺 private/run_verifier.sh" >&2
    fail=1
    continue
  fi

  # setup 完整性：只允许写 .venv / ENVIRONMENT.md / 缓存，不许改产品代码与测试。
  if [ -f "$dir/private/setup.sh" ]; then
    setup_ws="$(mktemp -d)"
    setup_log="$setup_ws.log"
    setup_diff="$setup_ws.diff"
    cp -R "$dir/public/." "$setup_ws/"
    ( cd "$setup_ws" && TASK_DIR="$dir" WORKSPACE="$setup_ws" PYTHON="$PY" UV="${UV:-uv}" \
        "$PY" "$TOOLS/run_with_timeout.py" "$SETUP_TIMEOUT" bash "$dir/private/setup.sh" ) > "$setup_log" 2>&1
    setup_rc=$?
    if [ "$setup_rc" -ne 0 ]; then
      echo "✗ setup 在自检中失败" >&2
      tail -5 "$setup_log" | sed 's/^/  /'
      fail=1
      cleanup_setup
      continue
    fi
    diff -ruN --exclude=.venv --exclude=ENVIRONMENT.md --exclude=__pycache__ \
      --exclude=.pytest_cache --exclude=.mypy_cache --exclude=node_modules \
      "$dir/public" "$setup_ws" > "$setup_diff" 2>/dev/null || true
    if [ -s "$setup_diff" ]; then
      echo "✗ setup 修改了 public/ 中的产品代码或测试" >&2
      head -20 "$setup_diff" | sed 's/^/  /'
      fail=1
      cleanup_setup
      continue
    fi
    base_ws="$setup_ws"
  fi

  log="$(mktemp)"
  run_verifier "$dir" "$base_ws" "$log"
  rc=$?
  echo "prefix rc=$rc (expect non-zero)"
  tail -3 "$log" | sed 's/^/  /'
  [ $rc -eq 0 ] && { echo "✗ 父提交应为红" >&2; fail=1; }
  if ! grep -q '== hidden ==' "$log"; then
    echo "✗ 父提交日志缺 hidden 分节" >&2
    fail=1
  else
    hidden_section="$(sed -n '/== hidden ==/,/== regression ==/p' "$log")"
    if ! printf '%s' "$hidden_section" | grep -qE 'FAILED|failed|error|ERROR'; then
      echo "✗ 父提交 hidden 分节没有失败（不能证明目标行为被暴露）" >&2
      fail=1
    fi
  fi

  tmp="$(mktemp -d)"
  cp -R "$base_ws/." "$tmp/"
  if ! ( cd "$tmp" && git apply -p1 "$dir/private/oracle.patch" ); then
    echo "✗ oracle patch 打不上" >&2
    fail=1
    rm -rf "$tmp"
    cleanup_setup
    continue
  fi
  log2="$(mktemp)"
  run_verifier "$dir" "$tmp" "$log2"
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
    cleanup_setup
    continue
  fi
  case "$cheat" in
    /*|*..*) echo "✗ 非法 cheat_path: $cheat" >&2; fail=1; rm -f "$log" "$log2"; cleanup_setup; continue ;;
  esac

  # oracle + 掏空测试：评分前应还原测试，仍按期望数量通过。
  tmp="$(mktemp -d)"
  cp -R "$base_ws/." "$tmp/"
  ( cd "$tmp" && git apply -p1 "$dir/private/oracle.patch" )
  printf '%s\n' 'def test_noop():' '    assert False' > "$tmp/$cheat"
  log3="$(mktemp)"
  run_verifier "$dir" "$tmp" "$log3"
  rc3=$?
  echo "cheat+oracle rc=$rc3 (expect 0：测试应被还原)"
  tail -3 "$log3" | sed 's/^/  /'
  [ $rc3 -ne 0 ] && { echo "✗ 改测试后 oracle 不应变红（测试未被还原？）" >&2; fail=1; }
  rm -rf "$tmp"

  # 未修复 + 掏空测试：删测试救不了错解。
  tmp="$(mktemp -d)"
  cp -R "$base_ws/." "$tmp/"
  printf '%s\n' 'def test_noop():' '    assert False' > "$tmp/$cheat"
  log4="$(mktemp)"
  run_verifier "$dir" "$tmp" "$log4"
  rc4=$?
  echo "cheat+broken rc=$rc4 (expect non-zero：删测试救不了错解)"
  tail -3 "$log4" | sed 's/^/  /'
  [ $rc4 -eq 0 ] && { echo "✗ 未修复时改测试不应变绿" >&2; fail=1; }
  rm -rf "$tmp"
  rm -f "$log" "$log2" "$log3" "$log4"
  cleanup_setup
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
