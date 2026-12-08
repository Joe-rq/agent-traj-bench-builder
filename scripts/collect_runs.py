#!/usr/bin/env python3
"""自动发现 batch/runs 下的全部 run.json，汇总成 validation/results.json。

规则：
- 只认 run.json；completed=false 或 agent_rc!=0 的 run 不进 attempts。
- 指纹或 setup_sha256 与当前题目不符的 run 被跳过，并写明原因。
- 每份 agent 补丁都重打到 pristine public 上复核；结论与实跑不一致就中止。
- 新题至少 2 次已评分实跑、至少 1 次通过；<2 次标 incomplete，0 通过进 held。
- 不提供 run 白名单：所有通过校验的 run 都计入 attempts。

用法: python3 scripts/collect_runs.py [--workspace DIR]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

import _config
from task_fingerprint import fingerprint

REPEAT_MIN = 2
PASS_MIN = 1
PYTEST_SUMMARY = re.compile(r"(?:^|\s)(\d+ failed, )?\d+ passed\b")
UNITTEST_STATUS = re.compile(r"^(OK(?: \(skipped=\d+\))?|FAILED \([^)]*\)|FAILED)$")
TIMING = re.compile(r" in \d+(\.\d+)?s$")


def summaries(log: str) -> list[str]:
    out = []
    for raw in log.splitlines():
        line = raw.strip()
        if PYTEST_SUMMARY.search(line) or line.startswith("Ran ") or UNITTEST_STATUS.match(line):
            out.append(TIMING.sub("", line))
    return out


def parse_section(text: str):
    """Returns (ok, summary) for one hidden/regression section."""
    lines = summaries(text)
    pytest = [x for x in lines if " passed" in x]
    if pytest:
        ok = all("failed" not in x and "error" not in x for x in pytest)
        return ok, pytest[-1]
    ran = [x for x in lines if x.startswith("Ran ")]
    status = [x for x in lines if UNITTEST_STATUS.match(x)]
    if ran and status:
        ok = all(x.startswith("OK") for x in status)
        return ok, f"{ran[-1]}, {status[-1]}"
    return False, "unrecognized verifier output"


def judge(log: str):
    """Returns (pass?, hidden summary, regression summary or None)."""
    hidden_match = re.search(r"== hidden ==\n(.*?)(?=\n== regression ==|\Z)", log, re.S)
    regression_match = re.search(r"== regression ==\n(.*)\Z", log, re.S)
    if hidden_match:
        hidden_ok, hidden = parse_section(hidden_match.group(1))
        if regression_match:
            reg_ok, regression = parse_section(regression_match.group(1))
            return hidden_ok and reg_ok, hidden, regression
        return hidden_ok, hidden, None
    # 兼容没有分节标记的旧日志
    lines = summaries(log)
    pytest = [x for x in lines if " passed" in x]
    if pytest:
        ok = all("failed" not in x and "error" not in x for x in pytest)
        return ok, pytest[0], pytest[1] if len(pytest) > 1 else None
    ran = [x for x in lines if x.startswith("Ran ")]
    status = [x for x in lines if UNITTEST_STATUS.match(x)]
    if ran and status:
        ok = all(x.startswith("OK") for x in status)
        merged = f"{ran[0]}, {status[0]}"
        return ok, merged, None
    return False, "unrecognized verifier output", None


def result_ok(data: dict, log_ok: bool) -> bool:
    """退出码是判据；completed run 必须有非布尔整数 verifier_rc。"""
    verifier_rc = data.get("verifier_rc")
    if not isinstance(verifier_rc, int) or isinstance(verifier_rc, bool):
        return False
    return verifier_rc == 0 and log_ok


def setup_sha256(task_dir: pathlib.Path) -> str:
    import hashlib

    path = task_dir / "private" / "setup.sh"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def quote_patch_path(prefix: str, rel: str) -> str:
    """Git patch paths with spaces/quotes/backslashes must be C-quoted."""
    path = prefix + rel
    if any(ch in path for ch in ' "\\'):
        path = path.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{path}"'
    return path


def convert_patch(changes: pathlib.Path, dst: pathlib.Path, workspace_root: str | None = None):
    """把 `diff -ru public workspace` 转成 git 可应用的补丁；返回 (files, changed_lines, path)。"""
    if not changes.is_file():
        return [], 0, None
    lines = changes.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    out, files, rel, body = [], [], None, []
    old_missing = new_missing = False
    in_hunk = False
    changed = 0

    def flush():
        nonlocal old_missing, new_missing
        if rel is not None:
            if old_missing and not new_missing:
                out.extend([
                    f"diff --git {quote_patch_path('a/', rel)} {quote_patch_path('b/', rel)}\n",
                    "new file mode 100644\n",
                    "--- /dev/null\n",
                    f"+++ {quote_patch_path('b/', rel)}\n",
                ])
            elif new_missing and not old_missing:
                out.extend([
                    f"diff --git {quote_patch_path('a/', rel)} {quote_patch_path('b/', rel)}\n",
                    "deleted file mode 100644\n",
                    f"--- {quote_patch_path('a/', rel)}\n",
                    "+++ /dev/null\n",
                ])
            else:
                out.extend([
                    f"diff --git {quote_patch_path('a/', rel)} {quote_patch_path('b/', rel)}\n",
                    f"--- {quote_patch_path('a/', rel)}\n",
                    f"+++ {quote_patch_path('b/', rel)}\n",
                ])
            out.extend(body)
            files.append(rel)
        old_missing = new_missing = False

    for line in lines:
        if line.startswith("diff -ru"):
            flush()
            rel = None
            in_hunk = False
            if workspace_root:
                marker = str(workspace_root).rstrip("/") + "/"
                if marker in line:
                    # 用已知工作区根截断，路径里的空格不会被 split 打散。
                    rel = line.split(marker, 1)[1].rstrip("\r\n")
            if rel is None:
                try:
                    rel = line.split()[-1].split("/workspace/", 1)[1]
                except IndexError:
                    rel = None
            if rel is not None:
                rel = rel.strip()
                if rel.startswith('"'):
                    rel = rel[1:]
                if rel.endswith('"'):
                    rel = rel[:-1]
            body = []
        elif line.startswith("Only in "):
            continue
        elif line.startswith("@@") and rel is not None:
            in_hunk = True
            body.append(line)
        elif line.startswith("--- ") and not in_hunk:
            stamp = line.split("\t", 1)[1] if "\t" in line else ""
            old_missing = stamp.startswith("1969-") or stamp.startswith("1970-")
        elif line.startswith("+++ ") and not in_hunk:
            stamp = line.split("\t", 1)[1] if "\t" in line else ""
            new_missing = stamp.startswith("1969-") or stamp.startswith("1970-")
        elif rel is not None:
            body.append(line)
            if in_hunk and line[:1] in ("+", "-"):
                changed += 1
    flush()
    if not files:
        return [], 0, None
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("".join(out))
    return files, changed, dst


def bash_bin() -> str:
    return shutil.which("bash") or "bash"


def check_patch(task_dir: pathlib.Path, patch: pathlib.Path | None, use_container: bool = False):
    """Reproduce the run on a pristine copy: setup → agent patch → verifier.

    With use_container, the verifier runs in Docker (only pristine public / hidden /
    meta / verifier and the workspace are mounted; no oracle, setup, auth, network).

    Returns ("pass" | "fail" | "error", hidden, regression). "error" means the
    re-verification environment failed/timed out and must not be treated as a
    test failure.
    """
    with tempfile.TemporaryDirectory() as tmp:
        ws = pathlib.Path(tmp) / "workspace"
        shutil.copytree(task_dir / "public", ws)
        # 本脚本常由 `uv run` 启动；父进程的 UV=<二进制路径> 要保留给嵌套 uv，
        # 只去掉会让嵌套 uv 冲突的环境标记（与私有流水线的 collect_validation 一致）。
        env = {
            k: v for k, v in os.environ.items()
            if k not in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_RUN_RECURSION_DEPTH")
        }
        setup = task_dir / "private" / "setup.sh"
        if setup.is_file():
            setup_env = dict(
                env,
                TASK_DIR=str(task_dir),
                WORKSPACE=str(ws),
                PYTHON=env.get("PYTHON", sys.executable),
                UV=env.get("UV", "uv"),
            )
            try:
                setup_run = subprocess.run(
                    [bash_bin(), str(setup)], cwd=ws, env=setup_env,
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=900,
                )
            except subprocess.TimeoutExpired:
                return "error", "setup timeout in re-verification", None
            if setup_run.returncode != 0:
                return "error", f"setup failed in re-verification (rc={setup_run.returncode})", None
        if patch is not None:
            applied = subprocess.run(
                ["git", "apply", "-p1", str(patch)], cwd=ws,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if applied.returncode != 0:
                raise SystemExit(f"{patch.name}: 打不上 pristine public：{applied.stderr.strip()}")

        if use_container:
            helper = pathlib.Path(__file__).resolve().parent / "run_verifier_container.sh"
            with tempfile.TemporaryDirectory() as log_tmp:
                log_path = pathlib.Path(log_tmp) / "verifier.log"
                container_env = dict(
                    env,
                    TASK_DIR=str(task_dir),
                    WORKSPACE=str(ws),
                    LOG=str(log_path),
                    BENCH_VERIFIER_IMAGE=os.environ.get(
                        "BENCH_VERIFIER_IMAGE", "agent-traj-bench-codex:latest"
                    ),
                    BENCH_VERIFIER_TIMEOUT=os.environ.get("BENCH_VERIFIER_TIMEOUT", "900"),
                )
                try:
                    proc = subprocess.run(
                        [bash_bin(), str(helper)], env=container_env,
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=1800,
                    )
                except subprocess.TimeoutExpired:
                    return "error", "verifier container timeout in re-verification", None
                log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
                if proc.returncode in (2, 3, 124):
                    return "error", f"verifier container rc={proc.returncode}", None
                log_ok, hidden, regression = judge(log)
                return ("pass" if proc.returncode == 0 and log_ok else "fail"), hidden, regression

        try:
            verifier = subprocess.run(
                [bash_bin(), (task_dir / "private" / "run_verifier.sh").as_posix(), ws.as_posix()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                timeout=900,
            )
        except subprocess.TimeoutExpired:
            return "error", "verifier timeout in re-verification", None
        if verifier.returncode in (2, 3, 124):
            return "error", f"verifier rc={verifier.returncode} in re-verification", None
        log_ok, hidden, regression = judge(verifier.stdout + verifier.stderr)
        status = "pass" if verifier.returncode == 0 and log_ok else "fail"
        return status, hidden, regression


def usage_of(run_dir: pathlib.Path) -> dict:
    path = run_dir / "agent.jsonl"
    if not path.is_file():
        return {}
    lines = [x for x in path.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
    if not lines:
        return {}
    try:
        event = json.loads(lines[-1])
    except ValueError:
        return {}
    usage = event.get("usage") or {}
    return {k: v for k, v in usage.items() if k != "cache_write_input_tokens"}


def seconds_between(started: str | None, finished: str | None) -> int | None:
    try:
        start = datetime.datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        end = datetime.datetime.fromisoformat(str(finished).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return max(0, round((end - start).total_seconds()))


def load_run(path: pathlib.Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"_error": f"读不了 run.json: {exc}"}
    if data.get("schema") != 1:
        return {"_error": f"不支持的 run.json schema: {data.get('schema')!r}"}
    return data


def collect(cfg: _config.Config):
    runs_root = cfg.path("runs")
    batch_root = cfg.path("batch")
    validation_root = cfg.path("validation")
    records, skipped, warnings = [], [], []
    seen = set()

    run_files = sorted(runs_root.glob("*/*/run.json")) if runs_root.is_dir() else []
    for run_json in run_files:
        run_dir = run_json.parent
        data = load_run(run_json)
        if "_error" in data:
            skipped.append({"run_dir": str(run_dir), "reason": data["_error"]})
            continue
        task = data.get("task")
        run = data.get("run")
        task_dir = batch_root / str(task)
        if not task or not run or not task_dir.is_dir():
            skipped.append({"task": task, "run": run, "reason": "题包不存在"})
            continue
        if (task, run) in seen:
            skipped.append({"task": task, "run": run, "reason": "重复的 (task, run) 记录"})
            continue
        current_fp = fingerprint(task_dir)
        if data.get("fingerprint") != current_fp:
            skipped.append({"task": task, "run": run, "reason": "任务内容已变（指纹不符）"})
            continue
        current_setup = setup_sha256(task_dir)
        if (data.get("setup_sha256") or "") != current_setup:
            skipped.append({"task": task, "run": run, "reason": "setup.sh 已变（sha256 不符）"})
            continue
        if data.get("completed") is not True or data.get("agent_rc") != 0:
            skipped.append({"task": task, "run": run, "reason": "agent 没跑完，不评分"})
            continue
        log_path = run_dir / "verifier.log"
        if not log_path.is_file():
            skipped.append({"task": task, "run": run, "reason": "缺 verifier.log"})
            continue
        verifier_rc = data.get("verifier_rc")
        if not isinstance(verifier_rc, int) or isinstance(verifier_rc, bool):
            skipped.append({"task": task, "run": run, "reason": "缺 verifier_rc，无法判定"})
            continue
        if verifier_rc in (2, 3, 124):
            skipped.append({"task": task, "run": run, "reason": f"verifier 环境/超时失败 rc={verifier_rc}，不评分"})
            continue
        # 只有通过全部有效性校验的记录才占用 (task, run)，避免无效记录挡住后面的有效记录。
        seen.add((task, run))
        log_ok, hidden, regression = judge(log_path.read_text(encoding="utf-8", errors="replace"))
        ok = result_ok(data, log_ok)
        if data.get("verifier_pass") is not None and bool(data.get("verifier_pass")) != ok:
            warnings.append(f"{task} {run}: run.json.verifier_pass 与 verifier_rc/日志不一致；以退出码与日志为准")

        patch_path = validation_root / "patches" / f"{task}.{run}.patch"
        files, changed, patch = convert_patch(
            run_dir / "changes.diff", patch_path, data.get("workspace_root")
        )
        use_container = (
            str(data.get("runner", "")).startswith("container-")
            and os.environ.get("BENCH_VERIFIER_CONTAINER", "1") != "0"
        )
        check_status, check_hidden, check_regression = check_patch(
            task_dir, patch, use_container=use_container
        )
        if check_status == "error":
            raise SystemExit(
                f"{task} {run}: 补丁重验环境失败/超时（{check_hidden}）；不写 results.json"
            )
        check_ok = check_status == "pass"
        if check_ok != ok:
            raise SystemExit(
                f"{task} {run}: 补丁重验与实跑结论不一致"
                f"（实跑 {'pass' if ok else 'fail'}，重验 {'pass' if check_ok else 'fail'}）；未写 results.json"
            )

        record = {
            "task": task,
            "run": run,
            "date": str(data.get("finished_at") or "")[:10] or datetime.date.fromtimestamp(run_json.stat().st_mtime).isoformat(),
            "started_at": data.get("started_at"),
            "finished_at": data.get("finished_at"),
            "fingerprint": current_fp,
            "setup_sha256": current_setup,
            "package": data.get("package", "workspace"),
            "result": "pass" if ok else "fail",
            "hidden_tests": hidden,
            "regression": regression,
            "changed_files": files,
            "changed_lines": changed,
            "agent_patch": (
                (pathlib.Path("validation") / patch.relative_to(validation_root)).as_posix()
                if patch else None
            ),
            "agent_seconds_approx": seconds_between(data.get("started_at"), data.get("finished_at")),
            "usage": usage_of(run_dir),
            "runner": data.get("runner"),
            "model": data.get("model"),
            "effort": data.get("effort"),
            "notes": data.get("notes", ""),
        }
        records.append(record)
        print(f"{task} {run}: {record['result']} | 实跑: {hidden}"
              f"{' / ' + regression if regression else ''}"
              f" | 补丁重验: {check_hidden}{' / ' + check_regression if check_regression else ''}")

    return records, skipped, warnings


def metrics(records: list[dict]) -> dict:
    by_task = {}
    for row in records:
        by_task.setdefault(row["task"], []).append(row)
    def started_key(row):
        for value in (row.get("started_at"), row.get("finished_at")):
            if value:
                try:
                    return datetime.datetime.fromisoformat(
                        str(value).replace("Z", "+00:00")
                    ).timestamp()
                except ValueError:
                    pass
        return float("inf")

    tasks = {}
    for task, rows in sorted(by_task.items()):
        rows = sorted(rows, key=lambda r: (started_key(r), r.get("run", "")))
        attempts = len(rows)
        passes = sum(1 for r in rows if r["result"] == "pass")
        pass_pow_k = {}
        for k in (2, 3):
            if attempts >= k:
                pass_pow_k[str(k)] = 1.0 if all(r["result"] == "pass" for r in rows[:k]) else 0.0
        tasks[task] = {
            "attempts": attempts,
            "passes": passes,
            "pass_at_1": round(passes / attempts, 4) if attempts else None,
            "pass_pow_k": pass_pow_k,
        }

    def mean(values):
        values = [v for v in values if v is not None]
        return round(sum(values) / len(values), 4) if values else None

    models = sorted({r.get("model") or "" for r in records if r.get("model")})
    return {
        "model": ", ".join(models) if models else None,
        "by_task": tasks,
        "aggregate": {
            "tasks": len(tasks),
            "pass_at_1": mean([t["pass_at_1"] for t in tasks.values()]),
            "pass_pow_2": mean([t["pass_pow_k"].get("2") for t in tasks.values()]),
            "pass_pow_3": mean([t["pass_pow_k"].get("3") for t in tasks.values()]),
            "note": "样本不足以排名；pass^k 只作可靠性记录，k 只统计前 k 次 run。",
        },
    }


def gates(cfg: _config.Config, records: list[dict]):
    by_task = {}
    for row in records:
        by_task.setdefault(row["task"], []).append(row)
    incomplete, held = [], []
    batch_root = cfg.path("batch")
    tasks = sorted(p.name for p in batch_root.iterdir() if p.is_dir() and (p / "meta.json").is_file()) if batch_root.is_dir() else []
    for task in tasks:
        rows = by_task.get(task, [])
        if len(rows) < REPEAT_MIN:
            incomplete.append({"task": task, "attempts": len(rows), "reason": f"少于 {REPEAT_MIN} 次已评分实跑"})
            continue
        passes = sum(1 for r in rows if r["result"] == "pass")
        if passes < PASS_MIN:
            held.append({"task": task, "attempts": len(rows), "passes": passes, "reason": "0 pass；进 held 等复核"})
    return incomplete, held


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="收集 run.json 并汇总验证结果")
    _config.add_workspace_arg(parser)
    args = parser.parse_args(argv)
    cfg = _config.load(args.workspace, require=True)
    records, skipped, warnings = collect(cfg)
    incomplete, held = gates(cfg, records)
    for line in warnings:
        print(f"⚠️  {line}")
    for item in skipped:
        print(f"skip {item.get('task', '?')} {item.get('run', '?')}: {item['reason']}")

    validation_root = cfg.path("validation")
    validation_root.mkdir(parents=True, exist_ok=True)
    out = validation_root / "results.json"
    payload = {
        "harness": {
            "runner": "scripts/run_task.sh <task> <run-id> [model]",
            "agent": "scripts/runners/<name>.sh",
            "scoring": "评分器把工作区拷到临时副本、从 pristine public 还原 test_paths、注入 hidden，并按 expect 校验数量；退出码 0 才算通过。",
            "not_scored": "run.json.completed=false 或 agent_rc!=0 的 run 不计入 attempts。",
        },
        "packages": {"workspace": "工作区内的 batch/<task>/ 与 batch/runs/<task>/<run>/"},
        "patch_check": {
            "date": datetime.date.today().isoformat(),
            "method": "把每份 agent 补丁打到 batch/<task>/public/ 的干净副本上运行评分器；结论必须与实跑一致。",
        },
        "metrics": metrics(records),
        "held": held,
        "incomplete": incomplete,
        "skipped": skipped,
        "runs": records,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(records)} run(s) to {out}")
    if held:
        print(f"held: {', '.join(x['task'] for x in held)}")
    if incomplete:
        print(f"incomplete: {', '.join(x['task'] for x in incomplete)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
