#!/usr/bin/env python3
"""从 batch/ 生成工作区内的本地发布包 release/tasks/。

每题只带 meta.release.keep 指定的子树；剥离 source 下属于私人轨迹的字段；
把 release.tags 的 category/difficulty 提升为顶层；按瘦身后的 public 重算指纹。
缺 source.license 的题直接拒绝；缺验证结果或结果已过期的题默认拒绝，
只有 meta.release.allow_unvalidated=true 或 --allow-unvalidated 才放行（示例/调试用）。

不做远程上传；推送仍由人执行。

用法: python3 scripts/build_release.py [--workspace DIR] [--task ID] [--allow-held] [--allow-unvalidated]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import _config
from collect_runs import PASS_MIN, REPEAT_MIN
from collect_runs import metrics as compute_metrics
from collect_runs import setup_sha256
from task_fingerprint import COVERS, fingerprint

TOOLS = pathlib.Path(__file__).resolve().parent
BASH = shutil.which("bash") or "bash"
IGNORE = shutil.ignore_patterns(
    ".git", "__pycache__", "*.pyc", ".venv", "node_modules",
    ".pytest_cache", ".mypy_cache", ".DS_Store",
)
PRIVATE_SOURCE_FIELDS = ("session_id", "session_span", "trajectory_evidence")
DROP_META_FIELDS = ("validation",)


def check_windows_path(item: str, where: str):
    if "\\" in item or re.match(r"^[A-Za-z]:", item):
        raise SystemExit(f"{where}: 拒绝 Windows 路径或反斜线穿越：{item}")


def check_task_links(task_dir: pathlib.Path):
    """Refuse any symlink or hard link in public/ or private/ before dereferencing copies."""
    for name in ("public", "private"):
        root = task_dir / name
        if root.is_symlink():
            raise SystemExit(f"{task_dir.name}: 禁止软链 {name}/ 本身")
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.is_symlink():
                raise SystemExit(f"{task_dir.name}: 禁止软链 {name}/{path.relative_to(root)}")
            if path.is_file() and path.stat().st_nlink > 1:
                raise SystemExit(f"{task_dir.name}: 禁止硬链 {name}/{path.relative_to(root)}")


def copy_keep(public: pathlib.Path, dst: pathlib.Path, keep: list[str]):
    if not isinstance(keep, list) or not keep:
        raise SystemExit("release.keep 必须是非空列表；空列表不会扩大成整个 public/")
    for item in keep:
        check_windows_path(item, "release.keep")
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


def run_gate(script: str, task_dir: pathlib.Path):
    result = subprocess.run(
        [sys.executable, str(TOOLS / script), str(task_dir)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise SystemExit(
            f"{task_dir.name}: {script} 未通过；先修静态闸再打包。\n"
            f"{result.stdout}{result.stderr}"
        )


def public_meta(meta: dict) -> dict:
    out = copy.deepcopy(meta)
    for key in DROP_META_FIELDS:
        out.pop(key, None)
    source = out.get("source", {})
    if isinstance(source, dict):
        for key in PRIVATE_SOURCE_FIELDS:
            source.pop(key, None)
    # 只接受白名单标签，禁止 release.tags 覆盖 source/evaluation/verifier。
    tags = meta.get("release", {}).get("tags", {}) or {}
    if isinstance(tags, dict):
        for key in ("category", "difficulty"):
            if tags.get(key):
                out[key] = tags[key]
    out["status"] = "released"
    out.pop("fingerprint", None)
    return out


def build_task(task_dir: pathlib.Path, tasks_root: pathlib.Path) -> bool:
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
    keep = release.get("keep")
    if not isinstance(keep, list) or not keep:
        raise SystemExit(f"{task_dir.name}: release.keep 必须是非空列表")
    run_gate("verify_meta.py", task_dir)
    run_gate("check_leaks.py", task_dir)
    check_task_links(task_dir)

    tasks_root.mkdir(parents=True, exist_ok=True)
    final = tasks_root / task_dir.name
    tmp = tasks_root / f".{task_dir.name}.tmp-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    try:
        (tmp / "public").mkdir(parents=True)
        copy_keep(task_dir / "public", tmp / "public", keep)
        for name in ("TASK.md",):
            src = task_dir / name
            if not src.is_file():
                raise SystemExit(f"{task_dir.name}: 缺 {name}")
            shutil.copy2(src, tmp / name)
        for src in sorted(task_dir.glob("REVIEW-*.md")):
            shutil.copy2(src, tmp / src.name)
        shutil.copytree(task_dir / "private", tmp / "private", symlinks=False, ignore=IGNORE)

        verifier = meta.get("verifier", {})
        for path in verifier.get("test_paths", []) or []:
            if not (tmp / "public" / path).exists():
                raise SystemExit(
                    f"{task_dir.name}: release.keep 裁掉了 verifier.test_paths：public/{path}"
                )
        cheat = verifier.get("cheat_path")
        if isinstance(cheat, str) and cheat and not (tmp / "public" / cheat).is_file():
            raise SystemExit(
                f"{task_dir.name}: release.keep 裁掉了 verifier.cheat_path：public/{cheat}"
            )

        meta_out = public_meta(meta)
        meta_out["fingerprint"] = {"algorithm": "sha256", "value": "", "covers": COVERS}
        out_meta = tmp / "meta.json"
        out_meta.write_text(json.dumps(meta_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        meta_out["fingerprint"]["value"] = fingerprint(tmp)
        out_meta.write_text(json.dumps(meta_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        # 裁剪后的题包必须自己可评分：在临时工作区跑一遍完整 selfcheck。
        check_ws = tasks_root / f".selfcheck-{task_dir.name}-{os.getpid()}"
        if check_ws.exists():
            shutil.rmtree(check_ws)
        try:
            (check_ws / "batch").mkdir(parents=True)
            (check_ws / "bench.toml").write_text(
                '[workspace]\nbatch = "batch"\n', encoding="utf-8"
            )
            shutil.copytree(tmp, check_ws / "batch" / task_dir.name, ignore=IGNORE)
            checked = subprocess.run(
                [BASH, str(TOOLS / "selfcheck.sh"), "--workspace", str(check_ws),
                 "--task", task_dir.name],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=1800,
            )
            if checked.returncode != 0:
                raise SystemExit(
                    f"{task_dir.name}: 裁剪后的发布包 selfcheck 未通过；"
                    "release.keep 可能裁掉了产品代码/测试。\n"
                    f"{checked.stdout}{checked.stderr}"
                )
        except subprocess.TimeoutExpired:
            raise SystemExit(f"{task_dir.name}: 发布包 selfcheck 超时")
        finally:
            shutil.rmtree(check_ws, ignore_errors=True)

        if final.exists():
            shutil.rmtree(final)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    files = sum(1 for p in final.rglob("*") if p.is_file())
    size = sum(p.stat().st_size for p in final.rglob("*") if p.is_file())
    print(f"{task_dir.name}: {files} 个文件, {size / 1024:.0f} KB")
    return True


def copy_validation(cfg: _config.Config, out_root: pathlib.Path, built: set[str]):
    dst = out_root / "validation"
    if dst.exists():
        shutil.rmtree(dst)
    src = cfg.path("validation")
    if not src.is_dir():
        return
    dst.mkdir(parents=True)
    results_path = src / "results.json"
    if results_path.is_file():
        results = json.loads(results_path.read_text(encoding="utf-8"))
        runs = [r for r in results.get("runs", []) if r.get("task") in built]
        filtered = {
            "harness": results.get("harness"),
            "packages": results.get("packages"),
            "patch_check": results.get("patch_check"),
            "metrics": compute_metrics(runs),
            "held": [x for x in results.get("held", []) if x.get("task") in built],
            "incomplete": [x for x in results.get("incomplete", []) if x.get("task") in built],
            "skipped": [x for x in results.get("skipped", []) if x.get("task") in built],
            "runs": runs,
        }
        (dst / "results.json").write_text(
            json.dumps(filtered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    patches = src / "patches"
    if patches.is_dir():
        (dst / "patches").mkdir(exist_ok=True)
        for path in sorted(patches.iterdir()):
            if path.is_file() and any(path.name.startswith(task + ".") for task in built):
                shutil.copy2(path, dst / "patches" / path.name)


def swap_dir(src: pathlib.Path, dst: pathlib.Path):
    """Replace dst with src; restore the old dst if the swap fails."""
    backup = dst.with_name(dst.name + f".old-{os.getpid()}")
    if backup.exists():
        shutil.rmtree(backup)
    if dst.exists():
        os.replace(dst, backup)
    try:
        os.replace(src, dst)
    except BaseException:
        if backup.exists() and not dst.exists():
            os.replace(backup, dst)
        raise
    if backup.exists():
        shutil.rmtree(backup)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成本地发布包")
    _config.add_workspace_arg(parser)
    parser.add_argument("--task", help="只构建一道题（不动 validation/dataset，也不清理其他题）")
    parser.add_argument("--allow-held", action="store_true", help="显式允许 held 题打包（仅调试用）")
    parser.add_argument("--allow-unvalidated", action="store_true", help="允许没有当前验证结果的题打包（仅调试用）")
    args = parser.parse_args(argv)
    cfg = _config.load(args.workspace, require=True)
    batch = cfg.path("batch")
    out_root = cfg.path("release")
    if not batch.is_dir():
        raise SystemExit(f"batch 目录不存在: {batch}")

    results_path = cfg.path("validation") / "results.json"
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.is_file() else None
    runs = results.get("runs", []) if results else []
    held = {x.get("task") for x in results.get("held", []) if x.get("task")} if results else set()
    incomplete = {x.get("task") for x in results.get("incomplete", []) if x.get("task")} if results else set()

    if args.task:
        tasks = [batch / args.task]
    else:
        tasks = sorted(p for p in batch.iterdir() if p.is_dir() and (p / "meta.json").is_file())
    blocked = [p.name for p in tasks if p.name in held and not args.allow_held]
    if blocked:
        raise SystemExit(
            f"{', '.join(blocked)}: 收集结果为 held；修复后重跑，或显式 --allow-held"
        )

    full = args.task is None
    staging = out_root / f".staging-{os.getpid()}" if full else None
    staging_tasks = (staging / "tasks") if staging is not None else (out_root / "tasks")
    if staging is not None:
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)

    built: set[str] = set()
    try:
        for task_dir in tasks:
            name = task_dir.name
            meta_path = task_dir / "meta.json"
            if not meta_path.is_file():
                continue
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            release = meta.get("release") or {}
            if release.get("enabled") is False or meta.get("status") == "held":
                # 不发布的题不要求验证结果；build_task 会跳过。
                if build_task(task_dir, staging_tasks):
                    built.add(name)
                elif not full:
                    stale = staging_tasks / name
                    if stale.exists():
                        shutil.rmtree(stale)
                continue
            allow_unvalidated = args.allow_unvalidated or bool(release.get("allow_unvalidated"))
            if not allow_unvalidated:
                if results is None:
                    raise SystemExit(
                        f"{name}: 缺 validation/results.json；先跑 collect_runs，"
                        "或显式 --allow-unvalidated（仅调试）"
                    )
                current_fp = fingerprint(task_dir)
                current_setup = setup_sha256(task_dir)
                valid = [
                    r for r in runs
                    if r.get("task") == name
                    and r.get("fingerprint") == current_fp
                    and (r.get("setup_sha256") or "") == current_setup
                ]
                if not valid:
                    raise SystemExit(
                        f"{name}: 没有同时匹配当前指纹与 setup 的验证记录（已过期或缺失）；重新 collect"
                    )
                attempts = len(valid)
                passes = sum(1 for r in valid if r.get("result") == "pass")
                if attempts < REPEAT_MIN:
                    raise SystemExit(
                        f"{name}: 有效实跑 {attempts} 次，少于 {REPEAT_MIN} 次；"
                        "补齐后重跑，或显式 --allow-unvalidated（仅调试）"
                    )
                if passes < PASS_MIN:
                    raise SystemExit(
                        f"{name}: 有效实跑 {attempts} 次、通过 {passes} 次（held）；修复后重跑"
                    )
            elif name in incomplete:
                print(f"⚠️ {name}: 收集结果为 incomplete（少于 2 次已评分实跑）")
            if build_task(task_dir, staging_tasks):
                built.add(name)
            elif not full:
                stale = staging_tasks / name
                if stale.exists():
                    shutil.rmtree(stale)

        if full:
            copy_validation(cfg, staging, built)
            swap_dir(staging_tasks, out_root / "tasks")
            val_src = staging / "validation"
            val_dst = out_root / "validation"
            if val_src.exists():
                swap_dir(val_src, val_dst)
            elif val_dst.exists():
                shutil.rmtree(val_dst)
            dataset = out_root / "dataset"
            if dataset.exists():
                shutil.rmtree(dataset)
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)

    if not built:
        print("没有可打包的题。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
