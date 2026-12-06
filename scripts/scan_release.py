#!/usr/bin/env python3
"""发布前扫描：本机路径、非示例邮箱、疑似密钥、私有仓/模型名。有命中即非零退出。

只报告文件、行号和规则名，不打印命中的内容。

用法: python3 scripts/scan_release.py [path ...]
      缺省扫描当前目录（跳过 .git、runs、.venv、缓存目录）。
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

SKIP = {".git", "runs", ".venv", "__pycache__", "node_modules", ".pytest_cache", ".mypy_cache", "_tmp", "index"}
EXAMPLE_DOMAINS = {
    "example.com", "example.org", "example.net", "example.invalid",
    "test.com", "localhost",
}
PLACEHOLDER_EMAILS = {"admin@mail.com", "feross@feross.org"}
RULES = {
    # 写死的本机绝对路径会带出用户名（macOS / Linux / Windows）
    "local-path": re.compile(r"/(?:Users|home)/[A-Za-z0-9_.-]+", re.I),
    "windows-path": re.compile(r"[A-Za-z]:[\\/]Users[\\/][^\\/\s]+", re.I),
    # 真实邮箱；示例域名除外
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "secret": re.compile(
        r"(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}"
        r"|gho_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
        r"|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}"
        r"|hf_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_-]{20,}"
        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
        r"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,})"
    ),
    # 私有仓名与内部模型名：公开物不应出现
    "private-ref": re.compile(r"agent-traj-bench" r"-workspace|gpt-6\.1-" r"sol"),
}


def files_under(path: pathlib.Path):
    if path.is_file():
        yield path
        return
    if not path.is_dir():
        return
    for p in sorted(path.rglob("*")):
        rel = p.relative_to(path)
        if any(part in SKIP for part in rel.parts):
            continue
        if p.is_file() and not p.is_symlink():
            yield p


def fragments(p: pathlib.Path, text: str):
    """JSON/JSONL 解码后扫描；object_pairs_hook 保留重复 key，其它文件按原文扫描。"""
    suffix = p.suffix.lower()
    if suffix == ".json":
        try:
            obj = json.loads(text, object_pairs_hook=lambda pairs: pairs)
        except ValueError:
            yield from text.splitlines()
            return
        yield from strings_in(obj)
        return
    if suffix == ".jsonl":
        for line in text.splitlines():
            try:
                obj = json.loads(line, object_pairs_hook=lambda pairs: pairs)
            except ValueError:
                yield line
                continue
            yield from strings_in(obj)
        return
    yield from text.splitlines()


def strings_in(obj):
    stack = [obj]
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            yield from value.splitlines()
        elif isinstance(value, dict):
            stack.extend(value.keys())
            stack.extend(value.values())
        elif isinstance(value, (list, tuple)):
            stack.extend(value)


def scan(paths: list[pathlib.Path]) -> int:
    hits = scanned = skipped = 0
    for path in paths:
        if not path.exists():
            print(f"missing path: {path}", file=sys.stderr)
            return 2
    for path in paths:
        for p in files_under(path):
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                skipped += 1
                print(f"skipped (not UTF-8 text): {p}")
                continue
            except OSError as exc:
                print(f"cannot read {p}: {exc}", file=sys.stderr)
                return 2
            scanned += 1
            for no, line in enumerate(fragments(p, text), 1):
                for name, rule in RULES.items():
                    if name == "email":
                        # 一行可能有多个邮箱；逐个排除示例域名，别让第一个示例地址掩盖后面的真实地址。
                        for match in rule.finditer(line):
                            address = match.group(0)
                            if address.split("@")[-1].lower() in EXAMPLE_DOMAINS:
                                continue
                            if address.lower() in PLACEHOLDER_EMAILS:
                                continue
                            hits += 1
                            print(f"{p}:{no}: {name}")
                        continue
                    if rule.search(line):
                        hits += 1
                        print(f"{p}:{no}: {name}")
    if scanned == 0:
        print("no text files scanned", file=sys.stderr)
        return 2
    print(f"scanned {scanned} text files, skipped {skipped}, {hits} hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(scan([pathlib.Path(a) for a in sys.argv[1:]] or [pathlib.Path.cwd()]))
