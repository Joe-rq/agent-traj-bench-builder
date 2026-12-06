#!/usr/bin/env python3
"""从 batch/ 生成工作区内的本地发布包 release/tasks/。

每题只带 meta.release.keep 指定的子树；剥离 source 下属于私人轨迹的字段；
把 release.tags 提升为顶层 category/difficulty；按瘦身后的 public 重算指纹。
缺 source.license 的题直接拒绝，不设过渡白名单。

不做远程上传；推送仍由人执行。

用法: python3 scripts/build_release.py [--workspace DIR] [--task ID]
"""
from __future__ import annotations

import argparse
import copy
import json
import pathlib
import shutil
import sys

import _config
from task_fingerprint import COVERS, fingerprint

IGNORE = shutil.ignore_patterns(
    ".git", "__pycache__", "*.pyc", ".venv", "node_modules",
    ".pytest_cache", ".mypy_cache", ".DS_Store",
)
PRIVATE_SOURCE_FIELDS = ("session_id", "session_span", "trajectory_evidence")
DROP_META_FIELDS = ("validation",)


def copy_keep(public: pathlib.Path, dst: pathlib.Path, keep: list[str]):
    for item in keep:
        pure = pathlib.PurePosixPath(item)
        if pure.is_absolute() or ".." in pure.parts:
            raise SystemExit(f"release.keep 拒绝绝对路径或 ..：{item}")
        src = public / item
        target = dst / item
        if item == ".":
            shutil.copytree(src, dst, symlinks=False, ignore=IGNORE, dirs_exist_ok=True)
        elif src.is_dir():
            shutil.copytree(src, target, symlinks=False, ignore=IGNORE, dirs_exist_ok=True)
        elif src.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
        else:
            raise SystemExit(f"release.keep 路径不存在：public/{item}")


def public_meta(meta: dict) -> dict:
    out = copy.deepcopy(meta)
    for key in DROP_META_FIELDS:
        out.pop(key, None)
    source = out.get("source", {})
    for key in PRIVATE_SOURCE_FIELDS:
        source.pop(key, None)
    tags = meta.get("release", {}).get("tags", {})
    out.update(tags)
    out["status"] = "released"
    out.pop("fingerprint", None)
    return out


def build_task(task_dir: pathlib.Path, out_root: pathlib.Path) -> bool:
    meta_path = task_dir / "meta.json"
    if not meta_path.is_file():
        return False
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    release = meta.get("release") or {}
    if not isinstance(release, dict):
        raise SystemExit(f"{task_dir.name}: release 必须是对象")
    if release.get("enabled") is False:
        print(f"skip {task_dir.name}: release.enabled=false")
        return False
    if meta.get("status") == "held":
        print(f"skip {task_dir.name}: status=held")
        return False
    source = meta.get("source") or {}
    if not isinstance(source, dict):
        raise SystemExit(f"{task_dir.name}: source 必须是对象")
    license_name = str(source.get("license", "")).strip()
    if not license_name or license_name.lower() == "unknown":
        raise SystemExit(
            f"{task_dir.name}: 缺 source.license；公开版拒绝打包。"
            "先确认源仓库许可并写进 meta.json。"
        )
    keep = release.get("keep") or ["."]

    out = out_root / "tasks" / task_dir.name
    if out.exists():
        shutil.rmtree(out)
    (out / "public").mkdir(parents=True)
    copy_keep(task_dir / "public", out / "public", keep)
    for name in ("TASK.md",):
        src = task_dir / name
        if not src.is_file():
            raise SystemExit(f"{task_dir.name}: 缺 {name}")
        shutil.copy2(src, out / name)
    for src in sorted(task_dir.glob("REVIEW-*.md")):
        shutil.copy2(src, out / src.name)
    shutil.copytree(task_dir / "private", out / "private", symlinks=False, ignore=IGNORE)

    meta_out = public_meta(meta)
    meta_out["fingerprint"] = {"algorithm": "sha256", "value": "", "covers": COVERS}
    out_meta = out / "meta.json"
    out_meta.write_text(json.dumps(meta_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    meta_out["fingerprint"]["value"] = fingerprint(out)
    out_meta.write_text(json.dumps(meta_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    files = sum(1 for p in out.rglob("*") if p.is_file())
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"{task_dir.name}: {files} 个文件, {size / 1024:.0f} KB -> {out}")
    return True


def copy_validation(cfg: _config.Config, out_root: pathlib.Path):
    src = cfg.path("validation")
    if not src.is_dir():
        return
    dst = out_root / "validation"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for name in ("results.json",):
        path = src / name
        if path.is_file():
            shutil.copy2(path, dst / name)
    patches = src / "patches"
    if patches.is_dir():
        shutil.copytree(patches, dst / "patches", symlinks=False, ignore=IGNORE)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成本地发布包")
    _config.add_workspace_arg(parser)
    parser.add_argument("--task", help="只构建一道题")
    args = parser.parse_args(argv)
    cfg = _config.load(args.workspace, require=True)
    batch = cfg.path("batch")
    out_root = cfg.path("release")
    if not batch.is_dir():
        raise SystemExit(f"batch 目录不存在: {batch}")

    if args.task:
        tasks = [batch / args.task]
    else:
        tasks = sorted(p for p in batch.iterdir() if p.is_dir() and (p / "meta.json").is_file())
    built = 0
    for task_dir in tasks:
        if build_task(task_dir, out_root):
            built += 1
    copy_validation(cfg, out_root)
    if built == 0:
        print("没有可打包的题。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
