#!/usr/bin/env bash
# 在 workspace 的临时副本里先还原测试、再注入隐藏测试并运行。不修改原 workspace。
# 退出码：0 = 通过；1 = 测试失败/数量不符；2 = 用法或目录错误；3 = 环境/依赖准备失败。
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
WS="${1:-$HERE/../public}"
META="$HERE/../meta.json"
[ -f "$META" ] || { echo "missing meta.json: $META" >&2; exit 2; }
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cp -R "$WS/." "$TMP/"

# agent 可能在运行后把 tests/ 换成指向宿主目录的软链；评分前先拒绝整个工作区里的软链，
# 否则后续 rm -rf "$TMP/tests/..." 会沿父目录软链删到宿主文件。
if find "$TMP" -type l -print -quit | grep -q .; then
  echo "workspace contains symlinks; refusing to score" >&2
  exit 2
fi

check_expect() {
  "$PY" - "$META" "$1" "$2" <<'PY'
import json
import re
import sys

meta = json.load(open(sys.argv[1], encoding="utf-8"))
section, log_path = sys.argv[2], sys.argv[3]
expect = meta.get("verifier", {}).get("expect", {}).get(section)
if not expect:
    print(f"✗ meta 缺少 verifier.expect.{section}", file=sys.stderr)
    sys.exit(1)

log = open(log_path, encoding="utf-8", errors="replace").read()
if expect.get("runner") == "pytest":
    matches = re.findall(r"(\d+) passed(?:, (\d+) deselected)?", log)
    if not matches:
        print("✗ 认不出 pytest 摘要", file=sys.stderr)
        sys.exit(1)
    passed, deselected = matches[-1]
    passed, deselected = int(passed), int(deselected or 0)
    if passed != expect.get("passed") or deselected != expect.get("deselected", 0):
        print(f"✗ {section}: 期望 {expect}，实际 passed={passed} deselected={deselected}", file=sys.stderr)
        sys.exit(1)
elif expect.get("runner") == "unittest":
    ran = re.search(r"Ran (\d+) tests?", log)
    if not ran:
        print("✗ 认不出 unittest 摘要", file=sys.stderr)
        sys.exit(1)
    skipped = re.search(r"skipped=(\d+)", log)
    actual_ran = int(ran.group(1))
    actual_skips = int(skipped.group(1)) if skipped else 0
    if actual_ran != expect.get("ran") or actual_skips > expect.get("max_skips", 0) or "OK" not in log:
        print(f"✗ {section}: 期望 {expect}，实际 ran={actual_ran} skipped={actual_skips}", file=sys.stderr)
        sys.exit(1)
else:
    print(f"✗ 未知 runner: {expect.get('runner')}", file=sys.stderr)
    sys.exit(1)
print(f"✓ {section}: {expect}")
PY
}

# 1) 先还原测试路径，再注入 hidden；顺序反了会把 hidden 覆盖回去。
"$PY" - "$META" > "$TMP/.test_paths" <<'PY'
import json
import sys

meta = json.load(open(sys.argv[1], encoding="utf-8"))
for path in meta.get("verifier", {}).get("test_paths", []):
    print(path)
PY
while IFS= read -r path; do
  [ -z "$path" ] && continue
  case "$path" in
    /*|*..*) echo "invalid test_paths: $path" >&2; exit 2 ;;
  esac
  src="$HERE/../public/$path"
  dst="$TMP/$path"
  [ -e "$src" ] || { echo "missing pristine path: public/$path" >&2; exit 2; }
  rm -rf "$dst"
  mkdir -p "$(dirname "$dst")"
  cp -R "$src" "$dst"
done < "$TMP/.test_paths"
rm -f "$TMP/.test_paths"

# 2) 注入 hidden
cp "$HERE/hidden/test_duration_hidden.py" "$TMP/tests/test_duration_hidden.py"

cd "$TMP" || exit 2
export PYTHONPATH="$TMP"

echo "== hidden =="
LOG_H="$TMP/.hidden.log"
"$PY" -m unittest discover -s tests -p 'test_duration_hidden.py' -v >"$LOG_H" 2>&1
rc=$?
cat "$LOG_H"
[ $rc -ne 0 ] && exit $rc
check_expect hidden "$LOG_H" || exit 1

echo "== regression =="
LOG_R="$TMP/.regression.log"
"$PY" -m unittest discover -s tests -p 'test_duration.py' -v >"$LOG_R" 2>&1
rc=$?
cat "$LOG_R"
[ $rc -ne 0 ] && exit $rc
check_expect regression "$LOG_R" || exit 1

exit 0
