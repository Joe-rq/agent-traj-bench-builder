#!/usr/bin/env python3
"""读取 bench.toml，解析工作区路径。

查找顺序：--workspace > BENCH_ROOT > 当前目录向上找 bench.toml > 本脚本所在仓根。
配置里的相对路径都相对 bench.toml 所在目录解析；`~` 会展开。

用法（给 shell 脚本取配置值）：
  python3 scripts/_config.py --workspace /path/to/ws --get agent.runner
  python3 scripts/_config.py --workspace /path/to/ws --path batch
  python3 scripts/_config.py --workspace /path/to/ws --root
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    sys.stderr.write("需要 Python 3.11+（tomllib）。\n")
    raise SystemExit(2)

DEFAULTS = {
    "workspace": {
        "index": "index",
        "candidates": "candidates",
        "batch": "batch",
        "runs": "batch/runs",
        "validation": "validation",
        "release": "release",
    },
    "scan": {
        "claude": {"root": "~/.claude/projects", "since": ""},
        "opencode": {"db": "~/.local/share/opencode/opencode.db", "since": ""},
        "codex": {"roots": ["~/.codex/sessions", "~/.codex/archived_sessions"]},
    },
    "agent": {
        "runner": "codex",
        "model": "",
        "effort": "high",
        "timeout_seconds": 2400,
    },
    "release": {
        "code_license": "MIT",
        "data_license": "CC-BY-4.0",
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into a copy of base."""
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _candidate_roots():
    cwd = pathlib.Path.cwd()
    for parent in (cwd, *cwd.parents):
        yield parent
    yield pathlib.Path(__file__).resolve().parent.parent


def find_root(explicit: str | None = None) -> pathlib.Path | None:
    if explicit is not None:
        # 显式 --workspace 必须精确指向含 bench.toml 的目录，不回退到 BENCH_ROOT/cwd。
        text = str(explicit).strip()
        if not text:
            return None
        try:
            resolved = pathlib.Path(text).expanduser().resolve()
        except OSError:
            return None
        return resolved if (resolved / "bench.toml").is_file() else None
    env = os.environ.get("BENCH_ROOT")
    if env is not None:
        text = str(env).strip()
        if not text:
            return None
        try:
            resolved = pathlib.Path(text).expanduser().resolve()
        except OSError:
            return None
        return resolved if (resolved / "bench.toml").is_file() else None
    for candidate in _candidate_roots():
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if (resolved / "bench.toml").is_file():
            return resolved
    return None


class Config:
    def __init__(self, root: pathlib.Path, data: dict, config_path: pathlib.Path | None = None):
        self.root = pathlib.Path(root).resolve()
        self.data = data
        self.config_path = config_path

    def get(self, dotted: str, default=None):
        node = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def path(self, name: str) -> pathlib.Path:
        raw = self.get(f"workspace.{name}") or DEFAULTS["workspace"].get(name, name)
        path = pathlib.Path(os.path.expanduser(str(raw)))
        return path if path.is_absolute() else (self.root / path)

    def scan_path(self, source: str, key: str) -> pathlib.Path | None:
        raw = self.get(f"scan.{source}.{key}")
        if raw in (None, ""):
            return None
        path = pathlib.Path(os.path.expanduser(str(raw)))
        return path if path.is_absolute() else (self.root / path)

    def scan_roots(self, source: str) -> list[pathlib.Path]:
        raw = self.get(f"scan.{source}.roots") or []
        if not isinstance(raw, list):
            return []
        out = []
        for item in raw:
            if not item:
                continue
            path = pathlib.Path(os.path.expanduser(str(item)))
            out.append(path if path.is_absolute() else (self.root / path))
        return out


def load(workspace: str | None = None, require: bool = True) -> Config:
    if workspace is not None:
        root = find_root(workspace)
        if root is None:
            raise SystemExit(f"--workspace 下找不到 bench.toml: {workspace!r}")
    else:
        root = find_root(None)
        if root is None and os.environ.get("BENCH_ROOT") is not None:
            raise SystemExit(f"BENCH_ROOT 下找不到 bench.toml: {os.environ.get('BENCH_ROOT')!r}")
    if root is None:
        if require:
            raise SystemExit(
                "找不到 bench.toml。请在目标工作区根目录运行，或用 --workspace 指定；"
                "新工作区可先运行 python3 scripts/init_workspace.py --dest <目录>。"
            )
        root = pathlib.Path.cwd()
        return Config(root, deep_merge(DEFAULTS, {}))
    config_path = root / "bench.toml"
    try:
        parsed = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SystemExit(f"读不了 {config_path}: {exc}")
    return Config(root, deep_merge(DEFAULTS, parsed), config_path)


def add_workspace_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--workspace",
        default=None,
        help="工作区根目录（含 bench.toml）；缺省用 BENCH_ROOT 或当前目录向上查找",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="读取 bench.toml")
    add_workspace_arg(parser)
    parser.add_argument("--get", help="取一个点分配置键")
    parser.add_argument("--path", help="取一个 workspace 路径（如 batch / runs / release）")
    parser.add_argument("--root", action="store_true", help="打印工作区根目录")
    args = parser.parse_args(argv)
    cfg = load(args.workspace, require=True)
    if args.root:
        print(cfg.root)
        return 0
    if args.path:
        print(cfg.path(args.path))
        return 0
    if args.get:
        value = cfg.get(args.get)
        if isinstance(value, (dict, list)):
            print(json.dumps(value, ensure_ascii=False))
        else:
            print("" if value is None else value)
        return 0
    parser.error("需要 --get / --path / --root 之一")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
