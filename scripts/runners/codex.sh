#!/usr/bin/env bash
# Codex 参考 runner：fresh CODEX_HOME，只链登录态；隔离用户级 AGENTS.md/config/memories。
# 输入环境变量（见 docs/runner-contract.md）：WORKSPACE, RUN_DIR, PROMPT, MODEL, EFFORT, TIMEOUT_SECONDS
# 输出：RUN_DIR/agent.jsonl, agent.stdout, agent.stderr, prompt.md, model.txt
set -uo pipefail
: "${WORKSPACE:?}" "${RUN_DIR:?}" "${PROMPT:?}"
MODEL="${MODEL:-}"
EFFORT="${EFFORT:-high}"
TIMEOUT_SECONDS="${TIMEOUT_SECONDS:-2400}"
REAL_CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python

case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) IS_WINDOWS=1 ;;
  *) IS_WINDOWS=0 ;;
esac

CLEAN_HOME="$(mktemp -d)"
AGENT_OUT="$(mktemp -d)"
trap 'rm -rf "$CLEAN_HOME" "$AGENT_OUT"' EXIT
if [ -f "$REAL_CODEX_HOME/auth.json" ]; then
  ln -s "$REAL_CODEX_HOME/auth.json" "$CLEAN_HOME/auth.json" 2>/dev/null || \
    cp "$REAL_CODEX_HOME/auth.json" "$CLEAN_HOME/auth.json"
else
  echo "⚠️ 找不到 $REAL_CODEX_HOME/auth.json；若 Codex 未登录，实跑会失败。" >&2
fi

# 提示词先落文件，经 stdin 喂给 codex；不拼进命令行。
printf '%s\n' "$PROMPT" > "$RUN_DIR/prompt.md"

ARGS=( exec -s workspace-write -C "$WORKSPACE" --skip-git-repo-check --ephemeral
       --ignore-user-config --ignore-rules
       -c 'approval_policy="never"'
       -c 'web_search="disabled"'
       -c "model_reasoning_effort=\"$EFFORT\""
       --json -o "$AGENT_OUT/last-message.txt" )
if [ -n "$MODEL" ]; then
  ARGS+=( -m "$MODEL" )
fi
if [ "$IS_WINDOWS" -eq 1 ]; then
  ARGS+=( -c 'windows.sandbox="unelevated"' )
fi

# 超时必须生效：没有 timeout/gtimeout 就不要裸跑，否则 TIMEOUT_SECONDS 形同虚设。
TIMEOUT_BIN="$(command -v timeout || command -v gtimeout || true)"
if [ -z "$TIMEOUT_BIN" ]; then
  echo "需要 timeout 或 gtimeout 才能保证 TIMEOUT_SECONDS 生效；请先安装（macOS: brew install coreutils）。" >&2
  exit 2
fi

# 最小环境：不把 TASK_DIR/BENCH_ROOT 与宿主 API key 传给 agent 进程。
RUN_ENV=(env -i PATH="$PATH" HOME="$HOME" CODEX_HOME="$CLEAN_HOME" \
  TMPDIR="${TMPDIR:-/tmp}" LANG="${LANG:-C.UTF-8}")
[ -n "${NO_PROXY:-}" ] && RUN_ENV+=("NO_PROXY=$NO_PROXY")
[ -n "${no_proxy:-}" ] && RUN_ENV+=("no_proxy=$no_proxy")
[ -n "${HTTP_PROXY:-}" ] && RUN_ENV+=("HTTP_PROXY=$HTTP_PROXY")
[ -n "${HTTPS_PROXY:-}" ] && RUN_ENV+=("HTTPS_PROXY=$HTTPS_PROXY")
[ -n "${http_proxy:-}" ] && RUN_ENV+=("http_proxy=$http_proxy")
[ -n "${https_proxy:-}" ] && RUN_ENV+=("https_proxy=$https_proxy")

"${RUN_ENV[@]}" "$TIMEOUT_BIN" "$TIMEOUT_SECONDS" codex "${ARGS[@]}" - \
  < "$RUN_DIR/prompt.md" > "$AGENT_OUT/agent.jsonl" 2> "$AGENT_OUT/agent.stderr"
rc=$?
cp "$AGENT_OUT/agent.jsonl" "$RUN_DIR/agent.jsonl" 2>/dev/null || : > "$RUN_DIR/agent.jsonl"
cp "$AGENT_OUT/agent.stderr" "$RUN_DIR/agent.stderr" 2>/dev/null || : > "$RUN_DIR/agent.stderr"
cp "$AGENT_OUT/last-message.txt" "$RUN_DIR/agent.stdout" 2>/dev/null || : > "$RUN_DIR/agent.stdout"

# fresh home 里的 auth 可能是副本，或 Codex 刷新后原子替换了软链。
# 只要副本更新就同步回真实 home——即使本次 run 因超时/断网失败，也不该丢掉已刷新的 refresh token。
if [ -f "$CLEAN_HOME/auth.json" ] && [ "$CLEAN_HOME/auth.json" -nt "$REAL_CODEX_HOME/auth.json" ]; then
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
    fh.write((model or configured or "codex-default") + "\n")
PY

exit "$rc"
