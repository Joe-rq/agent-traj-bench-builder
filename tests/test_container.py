import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import helpers

DOCKER = shutil.which("docker")


@unittest.skipUnless(DOCKER, "需要 docker")
class ContainerRunnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if subprocess.run([DOCKER, "info"], capture_output=True).returncode != 0:
            raise unittest.SkipTest("Docker daemon 未运行")
        cls.image = f"agent-traj-bench-codex-fake:{os.getpid()}"
        context = helpers.ROOT / "tests" / "fixtures" / "fake-codex"
        result = subprocess.run(
            [DOCKER, "build", "--platform", "linux/amd64", "-t", cls.image, str(context)],
            capture_output=True, text=True, timeout=600,
        )
        if result.returncode != 0:
            raise unittest.SkipTest(f"fake image build failed: {result.stderr[-500:]}")

    @classmethod
    def tearDownClass(cls):
        subprocess.run([DOCKER, "rmi", "-f", cls.image], capture_output=True)

    def test_container_runner_scores_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            result = helpers.bash(
                "run_task.sh", "--workspace", str(ws), "01-duration-cli", "run-container-fake",
                env={
                    "BENCH_RUNNER": "container-codex",
                    "BENCH_CONTAINER_IMAGE": self.image,
                },
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            run_json = json.loads(
                (ws / "batch" / "runs" / "01-duration-cli" / "run-container-fake" / "run.json")
                .read_text(encoding="utf-8")
            )
            self.assertTrue(run_json["completed"])
            self.assertFalse(run_json["verifier_pass"])
            self.assertEqual(run_json["runner"], "container-codex")


if __name__ == "__main__":
    unittest.main()
