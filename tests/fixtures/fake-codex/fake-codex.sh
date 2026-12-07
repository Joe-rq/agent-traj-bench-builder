#!/bin/sh
# 测试用假 codex：不联网；同时验证容器读不到宿主 /secret。
if cat /secret >/dev/null 2>&1; then
  printf 'CANARY_READ' > /out/last-message.txt
else
  printf 'CANARY_BLOCKED' > /out/last-message.txt
fi
printf '%s\n' '{"type":"turn.completed"}'
printf 'fake stderr\n' >&2
exit 0
