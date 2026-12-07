#!/usr/bin/env bash
# 容器版 Codex runner：隔离 agent 阶段（不是端到端安全）。
# 只挂载 workspace / 本次输出 / auth 副本；根只读、非 root UID、cap-drop ALL。
# 宿主 verifier 仍会执行 agent 改过的代码；不可信 agent 需要隔离 verifier/VM。
# 输入/输出契约与 codex.sh 相同；额外可设 BENCH_CONTAINER_IMAGE / BENCH_SYNC_AUTH /
# BENCH_CONTAINER_MEMORY / BENCH_CONTAINER_CPUS / BENCH_CONTAINER_PIDS。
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
MEMORY="${BENCH_CONTAINER_MEMORY:-4g}"
CPUS="${BENCH_CONTAINER_CPUS:-2}"
PIDS="${BENCH_CONTAINER_PIDS:-512}"

if [ "$(id -u)" -eq 0 ]; then
  echo "容器 runner 不应以 root 运行；请用普通用户（root 下 --user 0:0 不是隔离）。" >&2
  exit 2
fi

CLEAN_HOME="$(mktemp -d)"
AGENT_OUT="$(mktemp -d)"
CID="bench-codex-$$-$RANDOM"
CIDFILE="$RUN_DIR/container.cid"
case "$WORKSPACE$AGENT_OUT$CLEAN_HOME" in
  *,*) echo "路径不能含逗号（Docker --mount CSV）。" >&2; exit 2 ;;
esac

CODEX_ARGS=( exec -s danger-full-access -C /workspace --skip-git-repo-check --ephemeral
             --ignore-user-config --ignore-rules
             -c 'approval_policy="never"'
             -c 'web_search="disabled"'
             -c "model_reasoning_effort=\"$EFFORT\""
             --json -o /out/last-message.txt - )
if [ -n "$MODEL" ]; then
  CODEX_ARGS+=( -m "$MODEL" )
fi

DOCKER_ARGS=( run --rm -i --name "$CID" --cidfile "$CIDFILE" --read-only
              --tmpfs /tmp:rw,size=512m
              --cap-drop ALL
              --security-opt no-new-privileges
              --user "$(id -u):$(id -g)"
              --memory "$MEMORY" --memory-swap "$MEMORY"
              --cpus "$CPUS" --pids-limit "$PIDS"
              --ulimit nofile=1024:1024
              -e HOME=/auth -e CODEX_HOME=/auth
              -e HTTP_PROXY= -e HTTPS_PROXY= -e http_proxy= -e https_proxy=
              -e NO_PROXY= -e no_proxy= -e ALL_PROXY= -e all_proxy=
              --mount "type=bind,src=$WORKSPACE,dst=/workspace"
              --mount "type=bind,src=$AGENT_OUT,dst=/out"
              --mount "type=bind,src=$CLEAN_HOME,dst=/auth"
              -w /workspace )

if [ "${BENCH_CONTAINER_DRY_RUN:-0}" = "1" ]; then
  # 只打印参数，不写 prompt、不复制 auth、不注册 cleanup。
  printf '%s\n' "${DOCKER_ARGS[@]}" "$IMAGE" codex "${CODEX_ARGS[@]}"
  rm -rf "$CLEAN_HOME" "$AGENT_OUT"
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

printf '%s\n' "$PROMPT" > "$RUN_DIR/prompt.md"
if [ -f "$REAL_CODEX_HOME/auth.json" ]; then
  cp "$REAL_CODEX_HOME/auth.json" "$CLEAN_HOME/auth.json"
  chmod 600 "$CLEAN_HOME/auth.json" 2>/dev/null || true
else
  echo "⚠️ 找不到 $REAL_CODEX_HOME/auth.json；容器内 Codex 未登录。" >&2
fi
if [ "$SYNC_AUTH" = "1" ]; then
  echo "⚠️ BENCH_SYNC_AUTH=1 会把容器内 auth 副本回写宿主；仅可信 agent。" >&2
fi

cleanup() {
  if [ -f "$CIDFILE" ]; then
    docker rm -f "$(cat "$CIDFILE")" >/dev/null 2>&1 || true
    rm -f "$CIDFILE"
  fi
  rm -rf "$CLEAN_HOME" "$AGENT_OUT"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# 宿主只传 stdin；容器内 stdout/stderr 写临时目录，退出后再安全拷回 RUN_DIR。
"$PY" "$TOOLS/run_with_timeout.py" "$TIMEOUT_SECONDS" docker "${DOCKER_ARGS[@]}" \
  "$IMAGE" codex "${CODEX_ARGS[@]}" \
  < "$RUN_DIR/prompt.md" > "$AGENT_OUT/agent.jsonl" 2> "$AGENT_OUT/agent.stderr"
rc=$?

# 先强制停止容器，再读输出；避免 FIFO/软链阻塞或跟随宿主路径。
if [ -f "$CIDFILE" ]; then
  docker rm -f "$(cat "$CIDFILE")" >/dev/null 2>&1 || true
fi

# 只接受普通文件；拒绝软链/FIFO/设备/超大文件。O_NOFOLLOW 防输出路径被换成宿主软链。
if ! "$PY" - "$AGENT_OUT" "$RUN_DIR" <<'PY'
import os
import pathlib
import stat
import sys

src_root, dst_root = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
max_bytes = 100 * 1024 * 1024
mapping = {
    "agent.jsonl": "agent.jsonl",
    "agent.stderr": "agent.stderr",
    "last-message.txt": "agent.stdout",
}
for name, out_name in mapping.items():
    src = src_root / name
    dst = dst_root / out_name
    if not src.exists() and not src.is_symlink():
        dst.write_bytes(b"")
        continue
    fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            print(f"refusing non-regular output: {src}", file=sys.stderr)
            raise SystemExit(1)
        if st.st_size > max_bytes:
            print(f"output too large: {src} ({st.st_size} bytes)", file=sys.stderr)
            raise SystemExit(1)
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                print(f"output too large: {src}", file=sys.stderr)
                raise SystemExit(1)
            chunks.append(chunk)
        dst.write_bytes(b"".join(chunks))
    finally:
        os.close(fd)
PY
then
  echo "容器输出不是安全普通文件；不评分。" >&2
  exit 3
fi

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
