#!/usr/bin/env python3
"""把 release/tasks/ 打成一行一题的数据集文件，供 HuggingFace datasets 加载。

用法: python3 scripts/build_dataset.py [--workspace DIR]
输出: <workspace>/release/dataset/tasks.jsonl
"""
from __future__ import annotations

import argparse
import base64
import json
import pathlib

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


def row(task_dir: pathlib.Path, release_root: pathlib.Path, runs: list, metrics, license_info: dict):
    meta = json.loads((task_dir / "meta.json").read_text(encoding="utf-8"))
    private = task_dir / "private"
    for run in runs:
        rel = run.get("agent_patch")
        if rel:
            path = release_root / rel
            run["agent_patch"] = path.read_text(encoding="utf-8") if path.is_file() else ""
    return {
        "id": meta.get("id", task_dir.name),
        "title": meta.get("title", ""),
        "category": meta.get("category") or meta.get("release", {}).get("tags", {}).get("category"),
        "difficulty": meta.get("difficulty") or meta.get("release", {}).get("tags", {}).get("difficulty"),
        "instruction": (task_dir / "TASK.md").read_text(encoding="utf-8"),
        "extra_docs": {
            p.name: p.read_text(encoding="utf-8")
            for p in sorted(task_dir.glob("REVIEW-*.md"))
        },
        "workspace": tree(task_dir / "public"),
        "hidden_tests": tree(private / "hidden", "hidden/"),
        "oracle_patch": read(private / "oracle.patch")["content"],
        "verifier": read(private / "run_verifier.sh")["content"],
        "assertion_map": meta.get("assertion_map", []),
        "assertion_default": meta.get("assertion_default"),
        "verifier_expect": meta.get("verifier", {}).get("expect"),
        "verifier_test_paths": meta.get("verifier", {}).get("test_paths", []),
        "verifier_cheat_path": meta.get("verifier", {}).get("cheat_path"),
        "evaluation": meta.get("evaluation"),
        "pass_criteria": meta.get("verifier", {}).get("pass_criteria", ""),
        "baseline": meta.get("baseline", {}),
        "setup": (
            read(private / "setup.sh")["content"]
            if (private / "setup.sh").is_file() else ""
        ),
        "meta": meta,
        "validation": runs,
        "metrics": metrics,
        "source": meta.get("source", {}),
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
    count = 0
    with out.open("w", encoding="utf-8") as fh:
        for task_dir in sorted(tasks_dir.iterdir()) if tasks_dir.is_dir() else []:
            if not (task_dir / "meta.json").is_file():
                continue
            this = [r for r in runs if r.get("task") == task_dir.name]
            fh.write(json.dumps(row(task_dir, release_root, this, by_task.get(task_dir.name), license_info),
                               ensure_ascii=False) + "\n")
            count += 1
    print(f"wrote {count} row(s) to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
