#!/bin/sh
# 测试用假 codex：只写 turn.completed 与 last-message，不联网。
printf '%s\n' '{"type":"turn.completed"}'
printf 'fake-final' > /out/last-message.txt
printf 'fake stderr\n' >&2
exit 0
