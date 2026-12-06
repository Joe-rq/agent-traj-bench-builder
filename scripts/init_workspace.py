#!/usr/bin/env python3
"""初始化一个可用的 bench 工作区。

生成 bench.toml、index/、candidates/、batch/、batch/runs/、validation/、release/、_tmp/ 与 .gitignore。
不复制脚本：脚本留在本仓，运行时用 --workspace 指向新工作区，或在新工作区目录里运行本仓脚本。

用法: python3 scripts/init_workspace.py --dest ~/my-bench
"""
from __future__ import annotations

import argparse
import pathlib
import sys

def bench_toml(claude_root: str) -> str:
    root = str(claude_root).replace("\\", "/")
    return f"""# bench 工作区配置。路径相对于本文件所在目录。
[workspace]
index = "index"
candidates = "candidates"
batch = "batch"
runs = "batch/runs"
validation = "validation"
release = "release"

[scan.claude]
root = "{root}"
since = ""

[scan.opencode]
db = "~/.local/share/opencode/opencode.db"
since = ""

[scan.codex]
roots = ["~/.codex/sessions", "~/.codex/archived_sessions"]

[agent]
runner = "codex"
model = ""
effort = "high"
timeout_seconds = 2400

[release]
code_license = "MIT"
data_license = "CC-BY-4.0"

[release.sources]
"""

GITIGNORE = """# 生成物与本机数据：不入库
index/
batch/runs/
validation/
release/
_tmp/
.venv/
__pycache__/
*.pyc
.DS_Store
"""

CANDIDATES = """# 候选池

按「价值 × 难度 × 可验证 × 环境」四维打分；没有确定性判据的直接写「不推荐」。

| 会话 | 项目 | 价值 | 难度 | 可验证 | 环境 | 结论 | 备注 |
|---|---|---|---|---|---|---|---|
"""


def write(path: pathlib.Path, content: str, force: bool) -> None:
    if path.exists() and not force:
        print(f"skip (exists): {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print(f"write: {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="初始化 bench 工作区")
    parser.add_argument("--dest", required=True, help="目标目录")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的文件")
    parser.add_argument(
        "--claude-root",
        default="~/.claude/projects",
        help="写入 bench.toml 的 Claude 会话目录；示例可用 <builder>/examples/sessions",
    )
    args = parser.parse_args(argv)

    dest = pathlib.Path(args.dest).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("index", "candidates", "batch", "batch/runs", "validation", "release", "_tmp"):
        (dest / name).mkdir(parents=True, exist_ok=True)

    write(dest / "bench.toml", bench_toml(args.claude_root), args.force)
    write(dest / ".gitignore", GITIGNORE, args.force)
    write(dest / "candidates" / "CANDIDATES.md", CANDIDATES, args.force)
    print(f"\n工作区已就绪: {dest}")
    print("下一步：")
    print(f"  cd {dest}")
    print("  python3 <builder>/scripts/scan_claude.py")
    print("  python3 <builder>/scripts/dump_session.py <会话路径或 OpenCode session id>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
