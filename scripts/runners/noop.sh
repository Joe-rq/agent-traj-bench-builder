#!/usr/bin/env bash
# 测试用 runner：不调用模型，直接写一条 turn.completed，验证 run_task 的编排。
# 它不会改工作区，所以 verifier 通常判红；这是预期行为。
set -euo pipefail
: "${RUN_DIR:?}"
printf '%s\n' '{"type":"turn.completed","usage":{}}' > "$RUN_DIR/agent.jsonl"
: > "$RUN_DIR/agent.stdout"
printf '%s\n' 'noop runner: completed without calling a model' > "$RUN_DIR/agent.stderr"
printf '%s\n' 'noop' > "$RUN_DIR/model.txt"
exit 0
