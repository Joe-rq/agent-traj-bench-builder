#!/usr/bin/env python3
"""跨平台有界执行：run_with_timeout.py <seconds> <command...>；超时返回 124。

用于自检/实跑里的 setup 与 verifier，避免 macOS 没有 timeout/gtimeout 时无限等待。
"""
import subprocess
import sys


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("用法: run_with_timeout.py <seconds> <command...>", file=sys.stderr)
        return 2
    try:
        timeout = float(argv[1])
    except ValueError:
        print(f"非法超时: {argv[1]!r}", file=sys.stderr)
        return 2
    try:
        return subprocess.run(argv[2:], timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        print(f"timeout after {timeout}s: {' '.join(argv[2:])}", file=sys.stderr)
        return 124


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
