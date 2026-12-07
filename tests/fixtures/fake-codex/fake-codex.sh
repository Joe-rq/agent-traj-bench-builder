#!/bin/sh
# 测试用假 codex：不联网；验证宿主 /secret 不可读、根只读、UID 透传。
if [ -f /workspace/__fake_sleep ]; then
  sleep 600
fi

canary="CANARY_BLOCKED"
if cat /secret >/dev/null 2>&1; then
  canary="CANARY_READ"
fi
root="ROOT_BLOCKED"
if touch /root/.canary 2>/dev/null; then
  root="ROOT_WRITABLE"
fi
printf '%s ROOT=%s UID=%s' "$canary" "$root" "$(id -u)" > /out/last-message.txt
printf '%s\n' '{"type":"turn.completed"}'
printf 'fake stderr\n' >&2
exit 0
