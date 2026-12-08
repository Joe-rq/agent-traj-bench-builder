import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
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
            raise RuntimeError(f"fake image build failed: {result.stderr[-800:]}")

    @classmethod
    def tearDownClass(cls):
        subprocess.run([DOCKER, "rmi", "-f", cls.image], capture_output=True)

    def _run(self, ws, run_id, extra_env=None):
        env = {
            "BENCH_RUNNER": "container-codex",
            "BENCH_CONTAINER_IMAGE": self.image,
            # 假 codex 镜像没有 Python；这里只测 agent 容器，评分走宿主 verifier。
            "BENCH_VERIFIER_CONTAINER": "0",
        }
        if extra_env:
            env.update(extra_env)
        return helpers.bash(
            "run_task.sh", "--workspace", str(ws), "01-duration-cli", run_id, env=env
        )

    def test_container_runner_scores_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "secret").write_text("host-secret", encoding="utf-8")
            host_codex = root / "host-codex"
            host_codex.mkdir()
            auth = host_codex / "auth.json"
            auth.write_text('{"tokens":{"access_token":"fake"}}', encoding="utf-8")
            auth_before = auth.read_bytes()

            ws = helpers.copy_example_workspace(root / "ws")
            result = self._run(ws, "run-container-fake", {"CODEX_HOME": str(host_codex)})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            run_dir = ws / "batch" / "runs" / "01-duration-cli" / "run-container-fake"
            run_json = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
            self.assertTrue(run_json["completed"])
            self.assertFalse(run_json["verifier_pass"])
            self.assertEqual(run_json["runner"], "container-codex")

            stdout = (run_dir / "agent.stdout").read_text(encoding="utf-8")
            self.assertIn("CANARY_BLOCKED", stdout)
            self.assertIn("ROOT_BLOCKED", stdout)
            self.assertIn(f"UID={os.getuid()}", stdout)
            # 默认 BENCH_SYNC_AUTH=0，容器内对 auth 副本的修改不能回写宿主。
            self.assertEqual(auth.read_bytes(), auth_before)

    def test_container_timeout_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            bench = ws / "bench.toml"
            bench.write_text(
                bench.read_text(encoding="utf-8").replace(
                    "timeout_seconds = 2400", "timeout_seconds = 2"
                ),
                encoding="utf-8",
            )
            (ws / "batch" / "01-duration-cli" / "public" / "__fake_sleep").write_text(
                "", encoding="utf-8"
            )
            started = time.time()
            result = self._run(ws, "run-container-timeout")
            elapsed = time.time() - started
            self.assertLess(elapsed, 120, result.stdout + result.stderr)

            run_dir = ws / "batch" / "runs" / "01-duration-cli" / "run-container-timeout"
            run_json = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
            self.assertFalse(run_json["completed"])
            self.assertEqual(run_json["agent_rc"], 124)

            names = subprocess.run(
                [DOCKER, "ps", "-a", "--filter", "name=bench-codex-", "--format", "{{.Names}}"],
                capture_output=True, text=True,
            ).stdout.strip()
            self.assertEqual(names, "")


if __name__ == "__main__":
    unittest.main()
