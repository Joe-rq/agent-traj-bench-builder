#!/usr/bin/env python3
"""把 release/tasks/ 打成一行一题的数据集文件，供 HuggingFace datasets 加载。

写文件前校验必填字段、patch 引用与任务数；全部行通过后原子替换。
用法: python3 scripts/build_dataset.py [--workspace DIR]
输出: <workspace>/release/dataset/tasks.jsonl
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import pathlib
import re

import _config


def read(path: pathlib.Path):
    data = path.read_bytes()
    try:
        return {"encoding": "utf-8", "content": data.decode("utf-8")}
    except UnicodeDecodeError:
        return {"encoding": "base64", "content": base64.b64encode(data).decode("ascii")}


def tree(root: pathlib.Path, prefix: str = ""):
    out = []
    for path in sorted(x for x in root.rglob("*") if x.is_file()):
        out.append({"path": prefix + path.relative_to(root).as_posix(), **read(path)})
    return out


def require_text(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"dataset: {where} 必须是非空字符串")
    return value


def row(task_dir: pathlib.Path, release_root: pathlib.Path, runs: list, metrics, license_info: dict):
    meta = json.loads((task_dir / "meta.json").read_text(encoding="utf-8"))
    task_id = require_text(meta.get("id") or task_dir.name, f"{task_dir.name}.id")
    title = require_text(meta.get("title"), f"{task_dir.name}.title")
    verifier = meta.get("verifier")
    if not isinstance(verifier, dict):
        raise SystemExit(f"dataset: {task_dir.name}.verifier 必须是对象")
    pass_criteria = require_text(verifier.get("pass_criteria"), f"{task_dir.name}.verifier.pass_criteria")
    baseline = meta.get("baseline")
    if not isinstance(baseline, dict) or not baseline:
        raise SystemExit(f"dataset: {task_dir.name}.baseline 必须是非空对象")
    source = meta.get("source")
    if not isinstance(source, dict) or not str(source.get("license", "")).strip():
        raise SystemExit(f"dataset: {task_dir.name}.source.license 必须存在")
    if not (task_dir / "TASK.md").is_file():
        raise SystemExit(f"dataset: {task_dir.name} 缺 TASK.md")
    public = task_dir / "public"
    if not public.is_dir():
        raise SystemExit(f"dataset: {task_dir.name} 缺 public/")
    private = task_dir / "private"
    for name in ("oracle.patch", "run_verifier.sh"):
        if not (private / name).is_file():
            raise SystemExit(f"dataset: {task_dir.name} 缺 private/{name}")
    hidden = tree(private / "hidden", "hidden/")
    if not hidden:
        raise SystemExit(f"dataset: {task_dir.name} 的 hidden 为空")
    workspace = tree(public)
    if not workspace:
        raise SystemExit(f"dataset: {task_dir.name} 的 public 为空")

    for run in runs:
        rel = run.get("agent_patch")
        if rel:
            text = str(rel)
            pure = pathlib.PurePosixPath(text)
            if "\\" in text or re.match(r"^[A-Za-z]:", text) or pure.is_absolute() or ".." in pure.parts:
                raise SystemExit(f"dataset: agent_patch 拒绝绝对/Windows/.. 路径：{text}")
            path = (release_root / text).resolve()
            patches_root = (release_root / "validation" / "patches").resolve()
            if patches_root not in path.parents:
                raise SystemExit(f"dataset: agent_patch 越出 patches 目录：{text}")
            if not path.is_file():
                raise SystemExit(f"dataset: {task_dir.name} {run.get('run')} 的补丁不存在：{rel}")
            run["agent_patch"] = path.read_text(encoding="utf-8")

    return {
        "id": task_id,
        "title": title,
        "category": meta.get("category") or meta.get("release", {}).get("tags", {}).get("category"),
        "difficulty": meta.get("difficulty") or meta.get("release", {}).get("tags", {}).get("difficulty"),
        "instruction": (task_dir / "TASK.md").read_text(encoding="utf-8"),
        "extra_docs": {
            p.name: p.read_text(encoding="utf-8")
            for p in sorted(task_dir.glob("REVIEW-*.md"))
        },
        "workspace": workspace,
        "hidden_tests": hidden,
        "oracle_patch": read(private / "oracle.patch")["content"],
        "verifier": read(private / "run_verifier.sh")["content"],
        "assertion_map": meta.get("assertion_map", []),
        "assertion_default": meta.get("assertion_default"),
        "verifier_expect": verifier.get("expect"),
        "verifier_test_paths": verifier.get("test_paths", []),
        "verifier_cheat_path": verifier.get("cheat_path"),
        "evaluation": meta.get("evaluation"),
        "pass_criteria": pass_criteria,
        "baseline": baseline,
        "setup": (
            read(private / "setup.sh")["content"]
            if (private / "setup.sh").is_file() else ""
        ),
        "meta": meta,
        "validation": runs,
        "metrics": metrics,
        "source": source,
        "license": license_info,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成数据集 tasks.jsonl")
    _config.add_workspace_arg(parser)
    args = parser.parse_args(argv)
    cfg = _config.load(args.workspace, require=True)
    release_root = cfg.path("release")
    tasks_dir = release_root / "tasks"
    results_path = release_root / "validation" / "results.json"
    out = release_root / "dataset" / "tasks.jsonl"
    license_info = {
        "code": cfg.get("release.code_license", "MIT"),
        "data": cfg.get("release.data_license", "CC-BY-4.0"),
    }

    runs, by_task = [], {}
    if results_path.is_file():
        results = json.loads(results_path.read_text(encoding="utf-8"))
        runs = results.get("runs", [])
        by_task = results.get("metrics", {}).get("by_task", {})

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    count = 0
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            for task_dir in sorted(tasks_dir.iterdir()) if tasks_dir.is_dir() else []:
                if not (task_dir / "meta.json").is_file():
                    continue
                this = [r for r in runs if r.get("task") == task_dir.name]
                fh.write(json.dumps(
                    row(task_dir, release_root, this, by_task.get(task_dir.name), license_info),
                    ensure_ascii=False,
                ) + "\n")
                count += 1
        if count == 0:
            raise SystemExit("dataset: 没有可导出的题")
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    print(f"wrote {count} row(s) to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
