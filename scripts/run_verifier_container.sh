#!/usr/bin/env bash
# 在 Docker 容器里运行 task 的 private/run_verifier.sh。
# 只挂 pristine public / hidden / meta / verifier 与 agent workspace（均只读）；
# 不挂 oracle.patch / setup.sh / auth / runs。容器无网络、read-only 根、非 root UID。
#
# 输入: TASK_DIR, WORKSPACE, LOG
# 可选: BENCH_VERIFIER_IMAGE（默认 agent-traj-bench-codex:latest）
#       BENCH_VERIFIER_TIMEOUT（默认 900）
#       BENCH_VERIFIER_MEMORY / BENCH_VERIFIER_CPUS / BENCH_VERIFIER_PIDS
#       BENCH_VERIFIER_TMPFS（默认 512m）
set -uo pipefail
: "${TASK_DIR:?}" "${WORKSPACE:?}" "${LOG:?}"
TOOLS="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
IMAGE="${BENCH_VERIFIER_IMAGE:-agent-traj-bench-codex:latest}"
TIMEOUT="${BENCH_VERIFIER_TIMEOUT:-900}"
MEMORY="${BENCH_VERIFIER_MEMORY:-2g}"
CPUS="${BENCH_VERIFIER_CPUS:-2}"
PIDS="${BENCH_VERIFIER_PIDS:-512}"
TMPFS_SIZE="${BENCH_VERIFIER_TMPFS:-512m}"

if [ "$(id -u)" -eq 0 ]; then
  echo "verifier 容器不应以 root 运行；请用普通用户。" >&2
  exit 2
fi

PKG="$(mktemp -d)"
CIDDIR="$(mktemp -d)"
CIDFILE="$CIDDIR/cid"
CID="bench-verifier-$$-$RANDOM"
cleanup() {
  if [ -f "$CIDFILE" ]; then
    docker rm -f "$(cat "$CIDFILE")" >/dev/null 2>&1 || true
  fi
  rm -rf "$PKG" "$CIDDIR"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

mkdir -p "$PKG/public" "$PKG/private"
cp -R "$TASK_DIR/public/." "$PKG/public/"
if [ -f "$TASK_DIR/TASK.md" ]; then
  cp "$TASK_DIR/TASK.md" "$PKG/TASK.md"
fi
if [ ! -d "$TASK_DIR/private/hidden" ] || [ ! -f "$TASK_DIR/private/run_verifier.sh" ] || [ ! -f "$TASK_DIR/meta.json" ]; then
  echo "题包缺少 hidden / run_verifier.sh / meta.json。" >&2
  exit 2
fi
cp -R "$TASK_DIR/private/hidden" "$PKG/private/hidden"
cp "$TASK_DIR/private/run_verifier.sh" "$PKG/private/run_verifier.sh"
cp "$TASK_DIR/meta.json" "$PKG/meta.json"

case "$TASK_DIR$WORKSPACE$PKG" in
  *,*) echo "路径不能含逗号（Docker --mount CSV）。" >&2; exit 2 ;;
esac

DOCKER_ARGS=( run --rm --name "$CID" --cidfile "$CIDFILE" --read-only
              --network none
              --tmpfs "/tmp:rw,size=$TMPFS_SIZE"
              --cap-drop ALL
              --security-opt no-new-privileges
              --user "$(id -u):$(id -g)"
              --memory "$MEMORY" --memory-swap "$MEMORY"
              --cpus "$CPUS" --pids-limit "$PIDS"
              --ulimit nofile=1024:1024
              -e HOME=/tmp -e PYTHON=python3
              --mount "type=bind,src=$PKG,dst=/task,readonly"
              --mount "type=bind,src=$WORKSPACE,dst=/workspace,readonly"
              -w /tmp )

if [ "${BENCH_VERIFIER_DRY_RUN:-0}" = "1" ]; then
  printf '%s\n' "${DOCKER_ARGS[@]}" "$IMAGE" bash /task/private/run_verifier.sh /workspace
  exit 0
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "需要 docker 才能跑容器 verifier。" >&2
  exit 2
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker daemon 未运行；先启动 Docker Desktop 或 colima。" >&2
  exit 2
fi

"$PY" "$TOOLS/run_with_timeout.py" "$TIMEOUT" docker "${DOCKER_ARGS[@]}" \
  "$IMAGE" bash /task/private/run_verifier.sh /workspace \
  > "$LOG" 2>&1
rc=$?

if [ -f "$CIDFILE" ]; then
  docker rm -f "$(cat "$CIDFILE")" >/dev/null 2>&1 || true
fi

exit "$rc"
