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
trap 'rm -rf "$CLEAN_HOME"' EXIT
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
       -c 'web_search="disabled"'
       -c "model_reasoning_effort=\"$EFFORT\""
       --json -o "$RUN_DIR/last-message.txt" )
if [ -n "$MODEL" ]; then
  ARGS+=( -m "$MODEL" )
fi
if [ "$IS_WINDOWS" -eq 1 ]; then
  ARGS+=( -c 'windows.sandbox="unelevated"' )
fi

# macOS 默认没有 timeout；优先 timeout，其次 gtimeout，都没有就不加超时（由 runner 退出码兜底）。
TIMEOUT_BIN="$(command -v timeout || command -v gtimeout || true)"
if [ -n "$TIMEOUT_BIN" ]; then
  CODEX_HOME="$CLEAN_HOME" "$TIMEOUT_BIN" "$TIMEOUT_SECONDS" codex "${ARGS[@]}" - \
    < "$RUN_DIR/prompt.md" > "$RUN_DIR/agent.jsonl" 2> "$RUN_DIR/agent.stderr"
else
  CODEX_HOME="$CLEAN_HOME" codex "${ARGS[@]}" - \
    < "$RUN_DIR/prompt.md" > "$RUN_DIR/agent.jsonl" 2> "$RUN_DIR/agent.stderr"
fi
rc=$?
cp "$RUN_DIR/last-message.txt" "$RUN_DIR/agent.stdout" 2>/dev/null || : > "$RUN_DIR/agent.stdout"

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
