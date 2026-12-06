#!/usr/bin/env bash
# 容器版 Codex runner：OS 级文件系统隔离。
# 只挂载 workspace / 本次输出 / auth 副本；根只读、非 root UID、cap-drop ALL。
# 输入/输出契约与 codex.sh 相同；额外可设 BENCH_CONTAINER_IMAGE / BENCH_SYNC_AUTH。
set -uo pipefail
: "${WORKSPACE:?}" "${RUN_DIR:?}" "${PROMPT:?}"
TOOLS="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
IMAGE="${BENCH_CONTAINER_IMAGE:-agent-traj-bench-codex:latest}"
MODEL="${MODEL:-}"
EFFORT="${EFFORT:-high}"
TIMEOUT_SECONDS="${TIMEOUT_SECONDS:-2400}"
REAL_CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
SYNC_AUTH="${BENCH_SYNC_AUTH:-0}"

printf '%s\n' "$PROMPT" > "$RUN_DIR/prompt.md"
CLEAN_HOME="$(mktemp -d)"
AGENT_OUT="$(mktemp -d)"
CID="bench-codex-$$-$RANDOM"
cleanup() {
  docker rm -f "$CID" >/dev/null 2>&1 || true
  rm -rf "$CLEAN_HOME" "$AGENT_OUT"
}
trap cleanup EXIT

if [ -f "$REAL_CODEX_HOME/auth.json" ]; then
  cp "$REAL_CODEX_HOME/auth.json" "$CLEAN_HOME/auth.json"
  chmod 600 "$CLEAN_HOME/auth.json" 2>/dev/null || true
else
  echo "⚠️ 找不到 $REAL_CODEX_HOME/auth.json；容器内 Codex 未登录。" >&2
fi

CODEX_ARGS=( exec -s danger-full-access -C /workspace --skip-git-repo-check --ephemeral
             --ignore-user-config --ignore-rules
             -c 'approval_policy="never"'
             -c 'web_search="disabled"'
             -c "model_reasoning_effort=\"$EFFORT\""
             --json -o /out/last-message.txt - )
if [ -n "$MODEL" ]; then
  CODEX_ARGS+=( -m "$MODEL" )
fi

DOCKER_ARGS=( run --rm -i --name "$CID" --read-only
              --tmpfs /tmp:rw,size=512m
              --cap-drop ALL
              --security-opt no-new-privileges
              --user "$(id -u):$(id -g)"
              -e HOME=/auth -e CODEX_HOME=/auth
              -v "$WORKSPACE:/workspace"
              -v "$AGENT_OUT:/out"
              -v "$CLEAN_HOME:/auth"
              -w /workspace )

if [ "${BENCH_CONTAINER_DRY_RUN:-0}" = "1" ]; then
  printf '%s\n' "${DOCKER_ARGS[@]}" "$IMAGE" codex "${CODEX_ARGS[@]}"
  exit 0
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "需要 docker。" >&2
  exit 2
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker daemon 未运行；先启动 Docker Desktop 或 colima。" >&2
  exit 2
fi

# 宿主只传 stdin；容器内 stdout/stderr 写临时目录，退出后再拷回 RUN_DIR。
"$PY" "$TOOLS/run_with_timeout.py" "$TIMEOUT_SECONDS" docker "${DOCKER_ARGS[@]}" \
  "$IMAGE" codex "${CODEX_ARGS[@]}" \
  < "$RUN_DIR/prompt.md" > "$AGENT_OUT/agent.jsonl" 2> "$AGENT_OUT/agent.stderr"
rc=$?
cp "$AGENT_OUT/agent.jsonl" "$RUN_DIR/agent.jsonl" 2>/dev/null || : > "$RUN_DIR/agent.jsonl"
cp "$AGENT_OUT/agent.stderr" "$RUN_DIR/agent.stderr" 2>/dev/null || : > "$RUN_DIR/agent.stderr"
cp "$AGENT_OUT/last-message.txt" "$RUN_DIR/agent.stdout" 2>/dev/null || : > "$RUN_DIR/agent.stdout"

# 默认不同步 auth；BENCH_SYNC_AUTH=1 只对可信 agent 使用。
if [ "$SYNC_AUTH" = "1" ] && [ -f "$CLEAN_HOME/auth.json" ] && \
   [ "$CLEAN_HOME/auth.json" -nt "$REAL_CODEX_HOME/auth.json" ]; then
  cp "$CLEAN_HOME/auth.json" "$REAL_CODEX_HOME/auth.json"
fi

"$PY" - "$RUN_DIR/agent.jsonl" "$RUN_DIR/model.txt" "$MODEL" <<'PY'
import json
import sys

path, out, configured = sys.argv[1:4]
model = ""
try:
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            payload = event.get("payload") or {}
            if event.get("type") == "turn_context" and payload.get("model"):
                model = payload["model"]
                break
            if event.get("type") == "event_msg" and payload.get("type") == "thread_settings_applied":
                model = (payload.get("thread_settings") or {}).get("model", "")
                if model:
                    break
except OSError:
    pass
with open(out, "w", encoding="utf-8") as fh:
    fh.write((model or configured or "codex-container-default") + "\n")
PY

exit "$rc"
