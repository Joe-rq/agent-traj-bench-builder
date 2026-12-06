import json
import pathlib
import shutil
import tempfile
import unittest

import helpers


ORACLE_RUNNER = """#!/usr/bin/env bash
set -euo pipefail
: "${TASK_DIR:?}" "${WORKSPACE:?}" "${RUN_DIR:?}"
( cd "$WORKSPACE" && git apply -p1 "$TASK_DIR/private/oracle.patch" )
printf '%s\\n' '{"type":"turn.completed","usage":{}}' > "$RUN_DIR/agent.jsonl"
: > "$RUN_DIR/agent.stdout"
: > "$RUN_DIR/agent.stderr"
printf '%s\\n' 'oracle-runner' > "$RUN_DIR/model.txt"
"""


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self.ws = helpers.copy_example_workspace(self.tmp / "ws")
        self.oracle = self.tmp / "oracle_runner.sh"
        self.oracle.write_text(ORACLE_RUNNER, encoding="utf-8")
        self.oracle.chmod(0o755)

    def tearDown(self):
        self._tmp.cleanup()

    def run_noop(self, run_id):
        return helpers.bash(
            "run_task.sh", "--workspace", str(self.ws), "01-duration-cli", run_id,
            env={"BENCH_RUNNER": "noop"},
        )

    def run_oracle(self, run_id):
        return helpers.bash(
            "run_task.sh", "--workspace", str(self.ws), "01-duration-cli", run_id,
            env={"BENCH_RUNNER": str(self.oracle)},
        )

    def collect(self):
        result = helpers.python("collect_runs.py", "--workspace", str(self.ws))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads((self.ws / "validation" / "results.json").read_text(encoding="utf-8"))

    def test_full_chain(self):
        # 1) 一次 noop：完成但判红；收集后题标 incomplete。
        result = self.run_noop("run-noop-01")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        run_json = json.loads(
            (self.ws / "batch" / "runs" / "01-duration-cli" / "run-noop-01" / "run.json").read_text(encoding="utf-8")
        )
        self.assertTrue(run_json["completed"])
        self.assertFalse(run_json["verifier_pass"])
        results = self.collect()
        self.assertEqual(len(results["runs"]), 1)
        self.assertEqual([x["task"] for x in results["incomplete"]], ["01-duration-cli"])

        # 2) 第二次 noop：2 次 0 通过 → held。
        result = self.run_noop("run-noop-02")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        results = self.collect()
        self.assertEqual(len(results["runs"]), 2)
        self.assertEqual([x["task"] for x in results["held"]], ["01-duration-cli"])
        self.assertEqual(results["incomplete"], [])

        # 3) oracle run：1 次通过 → held 清空。
        result = self.run_oracle("run-oracle-03")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        run_json = json.loads(
            (self.ws / "batch" / "runs" / "01-duration-cli" / "run-oracle-03" / "run.json").read_text(encoding="utf-8")
        )
        self.assertTrue(run_json["verifier_pass"])
        results = self.collect()
        self.assertEqual(len(results["runs"]), 3)
        self.assertEqual(results["held"], [])
        self.assertEqual(results["incomplete"], [])
        self.assertEqual(results["metrics"]["by_task"]["01-duration-cli"]["passes"], 1)

        # 3b) 复制同一个 run 不能冒充第二次实跑。
        source = self.ws / "batch" / "runs" / "01-duration-cli" / "run-oracle-03"
        duplicate = self.ws / "batch" / "runs" / "01-duration-cli" / "run-dup-04"
        shutil.copytree(source, duplicate)
        results = self.collect()
        self.assertEqual(len(results["runs"]), 3)
        self.assertTrue(any("重复" in x.get("reason", "") for x in results["skipped"]))

        # 4) 发布包 + 数据集 + 扫描。
        release = helpers.python("build_release.py", "--workspace", str(self.ws))
        self.assertEqual(release.returncode, 0, release.stdout + release.stderr)
        release_task = self.ws / "release" / "tasks" / "01-duration-cli"
        self.assertTrue((release_task / "meta.json").is_file())
        meta = json.loads((release_task / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "released")
        self.assertNotIn("session_id", meta["source"])
        self.assertNotIn("validation", meta)

        scan = helpers.python("scan_release.py", str(self.ws / "release"))
        self.assertEqual(scan.returncode, 0, scan.stdout + scan.stderr)

        dataset = helpers.python("build_dataset.py", "--workspace", str(self.ws))
        self.assertEqual(dataset.returncode, 0, dataset.stdout + dataset.stderr)
        row = json.loads((self.ws / "release" / "dataset" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(row["id"], "01-duration-cli")
        self.assertEqual(row["category"], "cli/parsing")
        self.assertEqual(row["license"]["code"], "MIT")
        self.assertEqual(len(row["validation"]), 3)
        self.assertTrue(any(r.get("agent_patch") for r in row["validation"]))
        self.assertEqual(row["verifier_test_paths"], ["tests"])
        self.assertEqual(row["verifier_cheat_path"], "tests/test_duration.py")
        self.assertIn("ENVIRONMENT.md", row["setup"])
        self.assertEqual(row["meta"]["id"], "01-duration-cli")

        # 5) dataset 不应静默接受缺失的补丁引用。
        patch = self.ws / "release" / "validation" / "patches" / "01-duration-cli.run-oracle-03.patch"
        patch.unlink()
        dataset = helpers.python("build_dataset.py", "--workspace", str(self.ws))
        self.assertNotEqual(dataset.returncode, 0)
        self.assertIn("补丁不存在", dataset.stderr)

    def test_release_rejects_missing_license(self):
        meta_path = self.ws / "batch" / "01-duration-cli" / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["source"].pop("license")
        meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        result = helpers.python("build_release.py", "--workspace", str(self.ws))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("source.license", result.stderr)


if __name__ == "__main__":
    unittest.main()
