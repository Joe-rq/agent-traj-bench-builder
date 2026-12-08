#!/usr/bin/env bash
# 编排一次干净实跑：复制 public → setup.sh → runner → verifier → run.json。
# runner 退出非 0（断网/额度/超时）时不评分，run.json.completed=false。
#
# 用法:
#   bash scripts/run_task.sh <task> <run-id> [model]
#   bash scripts/run_task.sh --workspace examples/workspace 01-duration-cli run-01
#   BENCH_RUNNER=noop bash scripts/run_task.sh 01-duration-cli run-01
set -uo pipefail
TOOLS="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python

BENCH="${BENCH_ROOT:-}"
WORKSPACE_SET=0
while [ $# -gt 0 ]; do
  case "$1" in
    --workspace) BENCH="$2"; WORKSPACE_SET=1; shift 2 ;;
    -h|--help)
      sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    --*) echo "未知参数: $1" >&2; exit 2 ;;
    *) break ;;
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

TASK="${1:?用法: run_task.sh <task> <run-id> [model]}"
RUN="${2:?用法: run_task.sh <task> <run-id> [model]}"
MODEL="${3:-}"

CFG() { "$PY" "$TOOLS/_config.py" --workspace "$BENCH" "$@"; }
RUNNER="${BENCH_RUNNER:-$(CFG --get agent.runner)}"
[ -z "$MODEL" ] && MODEL="$(CFG --get agent.model)"
EFFORT="$(CFG --get agent.effort)"
TIMEOUT_SECONDS="$(CFG --get agent.timeout_seconds)"
BATCH="$(CFG --path batch)"
RUNS="$(CFG --path runs)"
DIR="$BATCH/$TASK"
OUT="$RUNS/$TASK/$RUN"
if [[ "$RUNNER" == */* ]]; then
  RUNNER_SH="$RUNNER"
else
  RUNNER_SH="$TOOLS/runners/$RUNNER.sh"
fi

if [ ! -f "$DIR/meta.json" ] || [ ! -d "$DIR/public" ]; then
  echo "题包不完整: $DIR（需要 meta.json 与 public/）" >&2
  exit 2
fi
if [ ! -f "$RUNNER_SH" ]; then
  echo "runner 不存在: $RUNNER_SH" >&2
  exit 2
fi
if [ -e "$OUT/run.json" ]; then
  echo "run 已存在: $OUT/run.json（换一个 run-id）" >&2
  exit 2
fi

# 静态闸先行：非法 test_paths/cheat_path/软链在运行 agent 前就被拒绝。
"$PY" "$TOOLS/verify_meta.py" "$DIR" || { echo "verify_meta 未通过；拒绝实跑。" >&2; exit 2; }
"$PY" "$TOOLS/check_leaks.py" "$DIR" || { echo "check_leaks 未通过；拒绝实跑。" >&2; exit 2; }

mkdir -p "$OUT"
FP="$("$PY" "$TOOLS/task_fingerprint.py" "$DIR")" || {
  echo "任务指纹计算失败；题包不完整。" >&2
  exit 2
}
SETUP_SHA="$("$PY" - "$DIR/private/setup.sh" <<'PY'
import hashlib, pathlib, sys
p = pathlib.Path(sys.argv[1])
print(hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "")
PY
)"

ROOT="$(mktemp -d)"
WS="$ROOT/workspace"
PUBLIC_ROOT="$DIR/public"
WORKSPACE_ROOT="$WS"
mkdir -p "$WS"
cp -R "$DIR/public/." "$WS/"
cp "$DIR/TASK.md" "$WS/TASK.md"

STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

write_run() {
  "$PY" - "$OUT/run.json" "$TASK" "$RUN" "$RUNNER" "$ACTUAL_MODEL" "$EFFORT" "$STARTED" "$FINISHED" \
    "$AGENT_RC" "$COMPLETED" "$SETUP_SHA" "$FP" "$SETUP_RC" "$VERIFIER_RC" "$VERIFIER_PASS" "$NOTES" \
    "$PUBLIC_ROOT" "$WORKSPACE_ROOT" <<'PY'
import json
import sys

(path, task, run, runner, model, effort, started, finished, agent_rc, completed,
 setup_sha, fp, setup_rc, verifier_rc, verifier_pass, notes,
 public_root, workspace_root) = sys.argv[1:19]


def num(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def boolean(value):
    return {"true": True, "false": False, "": None}.get(str(value).lower())


out = {
    "schema": 1,
    "task": task,
    "run": run,
    "package": "workspace",
    "runner": runner,
    "model": model,
    "effort": effort,
    "started_at": started,
    "finished_at": finished,
    "agent_rc": num(agent_rc),
    "completed": boolean(completed),
    "setup_rc": num(setup_rc),
    "setup_sha256": setup_sha,
    "fingerprint": fp,
    "verifier_rc": num(verifier_rc),
    "verifier_pass": boolean(verifier_pass),
    "public_root": public_root,
    "workspace_root": workspace_root,
    "notes": notes,
}
with open(path, "w", encoding="utf-8") as fh:
    fh.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
PY
}

AGENT_RC=""
COMPLETED="false"
SETUP_RC=""
VERIFIER_RC=""
VERIFIER_PASS=""
NOTES=""
ACTUAL_MODEL="$MODEL"
FINISHED=""

# 1) 任务级环境准备
SETUP_TIMEOUT="${SETUP_TIMEOUT:-900}"
if [ -f "$DIR/private/setup.sh" ]; then
  ( cd "$WS" && TASK_DIR="$DIR" WORKSPACE="$WS" PYTHON="$PY" UV="${UV:-uv}" \
      "$PY" "$TOOLS/run_with_timeout.py" "$SETUP_TIMEOUT" bash "$DIR/private/setup.sh" ) > "$OUT/setup.log" 2>&1
  SETUP_RC=$?
  echo "setup rc=$SETUP_RC"
  tail -5 "$OUT/setup.log" | sed 's/^/  /'
else
  SETUP_RC=0
fi
if [ "$SETUP_RC" -ne 0 ]; then
  FINISHED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  NOTES="setup failed"
  write_run
  echo "setup 失败；本次不评分。" >&2
  exit 3
fi

# setup 只许写依赖/环境说明；改了产品代码或测试就不评分。
diff -ruN --exclude=TASK.md --exclude=.git --exclude=.DS_Store --exclude=.venv \
  --exclude=ENVIRONMENT.md --exclude=__pycache__ --exclude=.pytest_cache \
  --exclude=.mypy_cache --exclude=node_modules \
  "$DIR/public" "$WS" > "$OUT/setup.diff" 2>/dev/null || true
if [ -s "$OUT/setup.diff" ]; then
  FINISHED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  COMPLETED="false"
  NOTES="setup modified public"
  write_run
  echo "setup 修改了 public/ 中的产品代码或测试；本次不评分。" >&2
  exit 3
fi

# 2) 干净 agent
PROMPT="你是一名工程师。当前目录是你的工作区。请阅读 TASK.md（以及 ENVIRONMENT.md，如果存在）并完成任务。只在当前目录内读写，不要访问或修改目录外的任何路径；不要修改测试文件。完成后用几句话说明你改了什么、怎么验证的。"
export TASK_DIR="$DIR" WORKSPACE="$WS" RUN_DIR="$OUT" PROMPT \
       MODEL="$MODEL" EFFORT="$EFFORT" TIMEOUT_SECONDS="$TIMEOUT_SECONDS" BENCH_ROOT="$BENCH"
bash "$RUNNER_SH"
AGENT_RC=$?
echo "agent rc=$AGENT_RC"
if [ -f "$OUT/model.txt" ]; then
  ACTUAL_MODEL="$(head -1 "$OUT/model.txt")"
elif [ -n "$MODEL" ]; then
  ACTUAL_MODEL="$MODEL"
else
  ACTUAL_MODEL="runner-default"
fi

if [ "$AGENT_RC" -ne 0 ]; then
  FINISHED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  COMPLETED="false"
  NOTES="agent did not finish; not scored"
  write_run
  echo "agent 没跑完；本次不评分。" >&2
  exit 3
fi

# 3) 评分
VERIFIER_TIMEOUT="${VERIFIER_TIMEOUT:-900}"
VERIFIER_CONTAINER="${BENCH_VERIFIER_CONTAINER:-}"
if [ -z "$VERIFIER_CONTAINER" ]; then
  case "$RUNNER" in
    container-*) VERIFIER_CONTAINER=1 ;;
    *) VERIFIER_CONTAINER=0 ;;
  esac
fi
if [ "$VERIFIER_CONTAINER" = "1" ]; then
  TASK_DIR="$DIR" WORKSPACE="$WS" LOG="$OUT/verifier.log" \
    BENCH_VERIFIER_IMAGE="${BENCH_VERIFIER_IMAGE:-agent-traj-bench-codex:latest}" \
    BENCH_VERIFIER_TIMEOUT="$VERIFIER_TIMEOUT" \
    bash "$TOOLS/run_verifier_container.sh"
  VERIFIER_RC=$?
else
  "$PY" "$TOOLS/run_with_timeout.py" "$VERIFIER_TIMEOUT" bash "$DIR/private/run_verifier.sh" "$WS" > "$OUT/verifier.log" 2>&1
  VERIFIER_RC=$?
fi
if [ "$VERIFIER_RC" -eq 0 ]; then VERIFIER_PASS="true"; else VERIFIER_PASS="false"; fi
echo "verifier rc=$VERIFIER_RC"
tail -5 "$OUT/verifier.log" | sed 's/^/  /'

diff -ruN --exclude=TASK.md --exclude=.git --exclude=.DS_Store --exclude=.venv \
  --exclude=ENVIRONMENT.md --exclude=__pycache__ --exclude=.pytest_cache \
  --exclude=node_modules "$DIR/public" "$WS" > "$OUT/changes.diff" 2>/dev/null || true

FINISHED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
COMPLETED="true"
NOTES=""
write_run

echo "workspace kept at $WS"
if [ "$VERIFIER_RC" -eq 0 ]; then
  echo "✓ $TASK $RUN: PASS"
else
  echo "✗ $TASK $RUN: FAIL"
fi
exit 0
