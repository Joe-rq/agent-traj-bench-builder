"""Shared helpers for the builder's own tests."""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
PY = sys.executable


def run(args, cwd=ROOT, env=None, timeout=180):
    merged = os.environ.copy()
    merged.setdefault("PYTHON", PY)
    if env:
        merged.update(env)
    return subprocess.run(
        args, cwd=str(cwd), env=merged, capture_output=True, text=True, timeout=timeout
    )


def python(script: str, *args, cwd=ROOT, env=None):
    return run([PY, str(SCRIPTS / script), *args], cwd=cwd, env=env)


def bash(script: str, *args, cwd=ROOT, env=None):
    return run(["bash", str(SCRIPTS / script), *args], cwd=cwd, env=env)


def copy_example_workspace(dst: pathlib.Path) -> pathlib.Path:
    shutil.copytree(
        ROOT / "examples" / "workspace",
        dst,
        ignore=shutil.ignore_patterns(
            "index", "runs", "validation", "release", "__pycache__", "*.pyc"
        ),
    )
    return dst


def copy_example_task(dst: pathlib.Path) -> pathlib.Path:
    src = ROOT / "examples" / "workspace" / "batch" / "01-duration-cli"
    shutil.copytree(src, dst / "01-duration-cli")
    return dst / "01-duration-cli"


def write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
