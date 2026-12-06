import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

import helpers

sys.path.insert(0, str(helpers.SCRIPTS))
import collect_runs  # noqa: E402


class ReviewFixesTest(unittest.TestCase):
    def test_config_explicit_workspace_no_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            invalid = pathlib.Path(tmp) / "nope"
            invalid.mkdir()
            result = helpers.python(
                "_config.py", "--workspace", str(invalid), "--root",
                env={"BENCH_ROOT": str(helpers.ROOT / "examples" / "workspace")},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("找不到 bench.toml", result.stderr)

    def test_scan_release_json_windows_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "meta.json"
            # 拆开写，避免本测试文件本身被 scan_release 当成命中。
            p.write_text(json.dumps({"p": "C:" + "\\Users\\alice\\secret.txt"}), encoding="utf-8")
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("windows-path", result.stdout)

    def test_scan_release_email_multiple_on_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "x.txt"
            p.write_text("dev@example.com " + "alice@" + "private-company.org\n", encoding="utf-8")
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("email", result.stdout)

    def test_scan_release_sk_proj(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "x.txt"
            p.write_text("sk-" + "proj-" + "A" * 40 + "\n", encoding="utf-8")
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("secret", result.stdout)

    def test_scan_release_private_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "x.txt"
            p.write_text("agent-traj-bench" + "-workspace\n", encoding="utf-8")
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("private-ref", result.stdout)

    @unittest.skipIf(os.name == "nt", "Windows 创建符号链接需要额外权限")
    def test_check_leaks_symlink_to_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            link = task / "public" / "answers"
            os.symlink("../private", link)
            result = helpers.python("check_leaks.py", str(task))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("可疑软链", result.stdout + result.stderr)

    def test_verify_meta_rejects_windows_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            meta = json.loads((task / "meta.json").read_text(encoding="utf-8"))
            meta["verifier"]["test_paths"] = ["..\\..\\bench.toml"]
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("verify_meta.py", str(task))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Windows", result.stderr)

    def test_collect_result_ok_requires_rc(self):
        self.assertFalse(collect_runs.result_ok({"verifier_rc": 1}, True))
        self.assertTrue(collect_runs.result_ok({"verifier_rc": 0}, True))
        self.assertFalse(collect_runs.result_ok({"verifier_rc": 0}, False))
        self.assertTrue(collect_runs.result_ok({}, True))

    def test_collect_judge_accepts_unittest_skip(self):
        log = "== hidden ==\nRan 3 tests in 0.01s\n\nOK (skipped=1)\n"
        ok, hidden, regression = collect_runs.judge(log)
        self.assertTrue(ok)
        self.assertIn("skipped=1", hidden)
        self.assertIsNone(regression)

    def test_metrics_sorts_by_started_at(self):
        rows = [
            {"task": "t", "result": "fail", "started_at": "2026-01-03T00:00:00Z"},
            {"task": "t", "result": "pass", "started_at": "2026-01-01T00:00:00Z"},
            {"task": "t", "result": "pass", "started_at": "2026-01-02T00:00:00Z"},
        ]
        metrics = collect_runs.metrics(rows)
        self.assertEqual(metrics["by_task"]["t"]["pass_pow_k"]["2"], 1.0)

    def test_convert_patch_handles_space_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            changes = pathlib.Path(tmp) / "changes.diff"
            workspace = "/tmp/ws space"
            changes.write_text(
                f"diff -ruN /tmp/public/a b.py {workspace}/a b.py\n"
                "--- /tmp/public/a b.py\n"
                "+++ /tmp/ws space/a b.py\n"
                "@@ -1 +1 @@\n"
                "-x\n"
                "+y\n",
                encoding="utf-8",
            )
            files, changed, patch = collect_runs.convert_patch(
                changes, pathlib.Path(tmp) / "out.patch", workspace
            )
            self.assertEqual(files, ["a b.py"])
            self.assertEqual(changed, 2)
            target = pathlib.Path(tmp) / "target"
            target.mkdir()
            (target / "a b.py").write_text("x\n", encoding="utf-8")
            applied = helpers.run(["git", "apply", "-p1", str(patch)], cwd=target)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertEqual((target / "a b.py").read_text(encoding="utf-8"), "y\n")

    def test_convert_patch_new_and_deleted_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            (a / "keep.txt").write_text("x", encoding="utf-8")
            (b / "keep.txt").write_text("x", encoding="utf-8")
            (a / "gone b.txt").write_text("old", encoding="utf-8")
            (b / "new b.txt").write_text("new", encoding="utf-8")
            diff = helpers.run(["diff", "-ruN", str(a), str(b)])
            changes = root / "changes.diff"
            changes.write_text(diff.stdout, encoding="utf-8")
            files, changed, patch = collect_runs.convert_patch(changes, root / "out.patch", str(b))
            self.assertEqual(set(files), {"gone b.txt", "new b.txt"})
            target = root / "target"
            shutil.copytree(a, target)
            applied = helpers.run(["git", "apply", "-p1", str(patch)], cwd=target)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertFalse((target / "gone b.txt").exists())
            self.assertEqual((target / "new b.txt").read_text(encoding="utf-8"), "new")

    def test_build_release_rejects_empty_keep(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            meta_path = ws / "batch" / "01-duration-cli" / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["release"]["keep"] = []
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("release.keep", result.stdout + result.stderr)

    def test_build_release_held_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            validation = ws / "validation"
            validation.mkdir()
            (validation / "results.json").write_text(
                json.dumps({"held": [{"task": "01-duration-cli"}]}), encoding="utf-8"
            )
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("held", result.stderr)

    def test_build_release_removes_stale_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            stale = ws / "release" / "tasks" / "old-task"
            stale.mkdir(parents=True)
            (stale / "x").write_text("x", encoding="utf-8")
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(stale.exists())


if __name__ == "__main__":
    unittest.main()
