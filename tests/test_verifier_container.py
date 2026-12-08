import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import helpers

DOCKER = shutil.which("docker")
ORACLE_RUNNER = """#!/usr/bin/env bash
set -euo pipefail
: "${TASK_DIR:?}" "${WORKSPACE:?}" "${RUN_DIR:?}"
( cd "$WORKSPACE" && git apply -p1 "$TASK_DIR/private/oracle.patch" )
printf '%s\\n' '{"type":"turn.completed","usage":{}}' > "$RUN_DIR/agent.jsonl"
: > "$RUN_DIR/agent.stdout"
: > "$RUN_DIR/agent.stderr"
printf '%s\\n' 'oracle-runner' > "$RUN_DIR/model.txt"
"""


@unittest.skipUnless(DOCKER, "需要 docker")
class VerifierContainerTest(unittest.TestCase):
    IMAGE = "python:3.11-slim"

    @classmethod
    def setUpClass(cls):
        if subprocess.run([DOCKER, "info"], capture_output=True).returncode != 0:
            raise unittest.SkipTest("Docker daemon 未运行")
        inspect = subprocess.run(
            [DOCKER, "image", "inspect", cls.IMAGE], capture_output=True
        )
        if inspect.returncode != 0:
            pulled = subprocess.run(
                [DOCKER, "pull", cls.IMAGE], capture_output=True, text=True, timeout=600
            )
            if pulled.returncode != 0:
                raise RuntimeError(f"pull {cls.IMAGE} failed: {pulled.stderr[-500:]}")

    def _run(self, ws, run_id, extra_env=None):
        env = {
            "BENCH_VERIFIER_CONTAINER": "1",
            "BENCH_VERIFIER_IMAGE": self.IMAGE,
        }
        if extra_env:
            env.update(extra_env)
        return helpers.bash(
            "run_task.sh", "--workspace", str(ws), "01-duration-cli", run_id, env=env
        )

    def test_container_verifier_parent_red(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            result = self._run(ws, "run-vc-noop", {"BENCH_RUNNER": "noop"})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            run_dir = ws / "batch" / "runs" / "01-duration-cli" / "run-vc-noop"
            run_json = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
            self.assertTrue(run_json["completed"])
            self.assertFalse(run_json["verifier_pass"])
            log = (run_dir / "verifier.log").read_text(encoding="utf-8")
            self.assertIn("== hidden ==", log)
            self.assertIn("FAILED", log)

    def test_container_verifier_oracle_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ws = helpers.copy_example_workspace(root / "ws")
            oracle = root / "oracle_runner.sh"
            oracle.write_text(ORACLE_RUNNER, encoding="utf-8")
            oracle.chmod(0o755)
            result = self._run(ws, "run-vc-oracle", {"BENCH_RUNNER": str(oracle)})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            run_dir = ws / "batch" / "runs" / "01-duration-cli" / "run-vc-oracle"
            run_json = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
            self.assertTrue(run_json["completed"])
            self.assertTrue(run_json["verifier_pass"])


if __name__ == "__main__":
    unittest.main()
