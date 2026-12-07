#!/usr/bin/env bash
# 从 cut/ 与 fix/ 生成一个带两个提交的临时 git 仓库，演示切点与 oracle。
# 用法: bash examples/duration-cli/make_repo.sh [目标目录]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="${1:-$(mktemp -d)/duration-cli}"
mkdir -p "$DEST"
# 先转绝对路径：后面会 cd 进仓库，再 cp fix 时相对 DEST 会失效。
DEST="$(cd "$DEST" && pwd)"

if [ -n "$(ls -A "$DEST" 2>/dev/null || true)" ]; then
  echo "目标目录非空: $DEST" >&2
  exit 2
fi
cp -R "$HERE/cut/." "$DEST/"
find "$DEST" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$DEST" -type f -name '*.pyc' -delete
cd "$DEST"
git init -q
git config user.name "duration-cli"
git config user.email "dev@example.com"
git add -A
GIT_AUTHOR_DATE="2026-01-01T10:00:00+00:00" GIT_COMMITTER_DATE="2026-01-01T10:00:00+00:00" \
  git commit -qm "duration-cli: single-unit parser"
git tag cut

cp -R "$HERE/fix/." "$DEST/"
find "$DEST" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$DEST" -type f -name '*.pyc' -delete
git add -A
GIT_AUTHOR_DATE="2026-01-01T12:00:00+00:00" GIT_COMMITTER_DATE="2026-01-01T12:00:00+00:00" \
  git commit -qm "fix: support multi-unit durations"
git tag fix

echo "repo: $DEST"
echo "cut: $(git rev-parse --short=12 cut)"
echo "fix: $(git rev-parse --short=12 fix)"
echo
echo "oracle（只含产品代码）:"
git diff cut fix -- duration_cli/parser.py
