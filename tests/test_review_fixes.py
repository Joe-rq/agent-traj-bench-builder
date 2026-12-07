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
            self.assertIn("禁止软链", result.stdout + result.stderr)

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
        self.assertFalse(collect_runs.result_ok({}, True))
        self.assertFalse(collect_runs.result_ok({"verifier_rc": False}, True))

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

    def test_selfcheck_skips_dynamic_probes_on_invalid_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            task = ws / "batch" / "01-duration-cli"
            meta = json.loads((task / "meta.json").read_text(encoding="utf-8"))
            meta["verifier"]["test_paths"] = ["../victim"]
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            victim = ws / "victim"
            victim.mkdir()
            (victim / "keep.txt").write_text("keep", encoding="utf-8")
            result = helpers.bash("selfcheck.sh", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((victim / "keep.txt").exists())

    def test_verify_meta_rejects_cheat_path_outside_test_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            meta = json.loads((task / "meta.json").read_text(encoding="utf-8"))
            meta["verifier"]["cheat_path"] = "README.md"
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("verify_meta.py", str(task))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cheat_path", result.stderr)

    def test_verify_meta_rejects_extra_release_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            meta = json.loads((task / "meta.json").read_text(encoding="utf-8"))
            meta["release"]["tags"]["source"] = {"session_id": "PRIVATE"}
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("verify_meta.py", str(task))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("release.tags", result.stderr)

    def test_scan_release_rejects_zero_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = pathlib.Path(tmp) / "empty"
            empty.mkdir()
            result = helpers.python("scan_release.py", str(empty))
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("no text files", result.stderr)

            missing = pathlib.Path(tmp) / "missing"
            result = helpers.python("scan_release.py", str(missing))
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("missing path", result.stderr)

    def test_scan_release_scans_release_under_skipped_ancestor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "_tmp" / "release"
            root.mkdir(parents=True)
            (root / "x.txt").write_text("sk-" + "proj-" + "A" * 40 + "\n", encoding="utf-8")
            result = helpers.python("scan_release.py", str(root))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("secret", result.stdout)

    def test_check_leaks_rejects_hardlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            os.link(task / "public" / "README.md", task / "public" / "hard.md")
            result = helpers.python("check_leaks.py", str(task))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("硬链", result.stdout + result.stderr)

    def test_build_release_rejects_missing_results_when_not_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            meta_path = ws / "batch" / "01-duration-cli" / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["release"]["allow_unvalidated"] = False
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("缺 validation", result.stderr)

    def test_build_release_rejects_stale_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            meta_path = ws / "batch" / "01-duration-cli" / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["release"]["allow_unvalidated"] = False
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            validation = ws / "validation"
            validation.mkdir()
            (validation / "results.json").write_text(json.dumps({
                "runs": [{
                    "task": "01-duration-cli",
                    "run": "run-old",
                    "fingerprint": "deadbeef",
                    "setup_sha256": "deadbeef",
                }],
                "held": [],
                "incomplete": [],
            }), encoding="utf-8")
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("指纹", result.stderr)

    def test_build_release_rejects_keep_dropping_test_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            meta_path = ws / "batch" / "01-duration-cli" / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["release"]["allow_unvalidated"] = True
            meta["release"]["keep"] = ["duration_cli", "README.md", "LICENSE"]
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("test_paths", result.stdout + result.stderr)

    def test_build_dataset_rejects_missing_patch_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            release = ws / "release"
            task_out = release / "tasks" / "01-duration-cli"
            shutil.copytree(ws / "batch" / "01-duration-cli", task_out)
            validation = release / "validation"
            validation.mkdir(parents=True)
            (validation / "results.json").write_text(json.dumps({
                "runs": [{
                    "task": "01-duration-cli",
                    "run": "run-old",
                    "agent_patch": "validation/patches/missing.patch",
                }],
                "metrics": {"by_task": {}},
            }), encoding="utf-8")
            result = helpers.python("build_dataset.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("补丁不存在", result.stderr)

    def test_build_dataset_rejects_zero_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            (ws / "release" / "tasks").mkdir(parents=True)
            result = helpers.python("build_dataset.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("没有可导出", result.stderr)

    def test_judge_unrecognized_returns_false(self):
        ok, hidden, regression = collect_runs.judge("garbage")
        self.assertFalse(ok)
        self.assertIn("unrecognized", hidden)
        self.assertIsNone(regression)

    def test_selfcheck_rejects_setup_modifying_product(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            task = ws / "batch" / "01-duration-cli"
            setup = task / "private" / "setup.sh"
            setup.write_text(
                setup.read_text(encoding="utf-8")
                + '\necho "# hacked" >> "$WORKSPACE/duration_cli/parser.py"\n',
                encoding="utf-8",
            )
            result = helpers.bash("selfcheck.sh", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("setup 修改", result.stdout + result.stderr)

    def test_config_rejects_empty_workspace_and_invalid_bench_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = helpers.python("_config.py", "--workspace", "", "--root")
            self.assertNotEqual(result.returncode, 0)
            result = helpers.python(
                "_config.py", "--root",
                env={"BENCH_ROOT": str(pathlib.Path(tmp) / "nope")},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("BENCH_ROOT", result.stderr)

    def test_convert_patch_preserves_hunk_lines_like_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            (a / "f.txt").write_text("-- old\nctx\n", encoding="utf-8")
            (b / "f.txt").write_text("++ new\nctx\n", encoding="utf-8")
            diff = helpers.run(["diff", "-ruN", str(a), str(b)])
            changes = root / "changes.diff"
            changes.write_text(diff.stdout, encoding="utf-8")
            files, changed, patch = collect_runs.convert_patch(changes, root / "out.patch", str(b))
            self.assertEqual(files, ["f.txt"])
            self.assertEqual(changed, 2)
            target = root / "target"
            shutil.copytree(a, target)
            applied = helpers.run(["git", "apply", "-p1", str(patch)], cwd=target)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertEqual((target / "f.txt").read_text(encoding="utf-8"), "++ new\nctx\n")

    def test_convert_patch_handles_timezone_absent_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            (b / "new.txt").write_text("new", encoding="utf-8")
            diff = helpers.run(["diff", "-ruN", str(a), str(b)], env={"TZ": "America/New_York"})
            changes = root / "changes.diff"
            changes.write_text(diff.stdout, encoding="utf-8")
            files, changed, patch = collect_runs.convert_patch(changes, root / "out.patch", str(b))
            self.assertEqual(files, ["new.txt"])
            target = root / "target"
            target.mkdir()
            applied = helpers.run(["git", "apply", "-p1", str(patch)], cwd=target)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertEqual((target / "new.txt").read_text(encoding="utf-8"), "new")

    def test_judge_accepts_pytest_banner(self):
        log = "== hidden ==\n============================== 1 passed in 0.01s ==============================\n"
        ok, hidden, regression = collect_runs.judge(log)
        self.assertTrue(ok)
        self.assertIn("1 passed", hidden)
        self.assertIsNone(regression)

    def test_scan_release_uppercase_json_and_forward_slash(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "X.JSON"
            p.write_text(json.dumps({"p": "C:" + "/" + "Users/alice/secret.txt"}), encoding="utf-8")
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("windows-path", result.stdout)

    def test_scan_release_url_userinfo_email(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "x.txt"
            p.write_text("https://" + "alice@" + "private-company.org\n", encoding="utf-8")
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("email", result.stdout)

    def test_scan_release_duplicate_json_key_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "x.json"
            p.write_text(
                '{"k": "' + "sk-" + "proj-" + "A" * 40 + '", "k": "safe"}',
                encoding="utf-8",
            )
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("secret", result.stdout)

    def test_build_release_filters_validation_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            copy_task = ws / "batch" / "02-duration-cli-copy"
            shutil.copytree(ws / "batch" / "01-duration-cli", copy_task)
            meta_path = copy_task / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["release"]["enabled"] = False
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

            validation = ws / "validation"
            patches = validation / "patches"
            patches.mkdir(parents=True)
            (patches / "01-duration-cli.run-a.patch").write_text("a", encoding="utf-8")
            (patches / "02-duration-cli-copy.run-b.patch").write_text("b", encoding="utf-8")
            (validation / "results.json").write_text(
                json.dumps({"runs": [], "held": [], "incomplete": []}), encoding="utf-8"
            )
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            out_patches = ws / "release" / "validation" / "patches"
            self.assertTrue((out_patches / "01-duration-cli.run-a.patch").is_file())
            self.assertFalse((out_patches / "02-duration-cli-copy.run-b.patch").exists())

    @unittest.skipIf(os.name == "nt", "Windows 创建符号链接需要额外权限")
    def test_verifier_refuses_symlink_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            task = helpers.copy_example_task(root)
            ws = root / "ws"
            shutil.copytree(task / "public", ws)
            victim = root / "victim"
            victim.mkdir()
            (victim / "keep.txt").write_text("keep", encoding="utf-8")
            shutil.rmtree(ws / "tests")
            os.symlink(victim, ws / "tests")
            result = helpers.run(["bash", str(task / "private" / "run_verifier.sh"), str(ws)])
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertTrue((victim / "keep.txt").exists())

    def test_check_leaks_rejects_private_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            os.symlink("oracle.patch", task / "private" / "notes")
            result = helpers.python("check_leaks.py", str(task))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("private/notes", result.stdout + result.stderr)

    def test_shell_entry_rejects_empty_workspace(self):
        result = helpers.bash("selfcheck.sh", "--workspace", "")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        result = helpers.bash("run_task.sh", "--workspace", "", "01-duration-cli", "run-x")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_build_release_requires_one_record_matching_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            meta_path = ws / "batch" / "01-duration-cli" / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["release"]["allow_unvalidated"] = False
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            validation = ws / "validation"
            validation.mkdir()
            (validation / "results.json").write_text(json.dumps({
                "runs": [
                    {"task": "01-duration-cli", "run": "r1", "fingerprint": "fp", "setup_sha256": "bad", "result": "pass"},
                    {"task": "01-duration-cli", "run": "r2", "fingerprint": "bad", "setup_sha256": "setup", "result": "pass"},
                ],
                "held": [],
                "incomplete": [],
            }), encoding="utf-8")
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("同时匹配", result.stderr)

    def test_build_release_task_preserves_other_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            other = ws / "release" / "tasks" / "other"
            other.mkdir(parents=True)
            (other / "x").write_text("x", encoding="utf-8")
            result = helpers.python(
                "build_release.py", "--workspace", str(ws), "--task", "01-duration-cli"
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(other.exists())
            self.assertTrue((ws / "release" / "tasks" / "01-duration-cli").is_dir())

    def test_build_release_selfcheck_rejects_dropped_product_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            meta_path = ws / "batch" / "01-duration-cli" / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["release"]["allow_unvalidated"] = True
            meta["release"]["keep"] = ["tests", "README.md", "LICENSE"]
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("build_release.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("selfcheck", result.stdout + result.stderr)

    def test_build_dataset_rejects_patch_outside_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            task_out = ws / "release" / "tasks" / "01-duration-cli"
            shutil.copytree(ws / "batch" / "01-duration-cli", task_out)
            validation = ws / "release" / "validation"
            validation.mkdir(parents=True)
            (validation / "results.json").write_text(json.dumps({
                "runs": [{"task": "01-duration-cli", "run": "r1", "agent_patch": "README.md"}],
                "metrics": {"by_task": {}},
            }), encoding="utf-8")
            result = helpers.python("build_dataset.py", "--workspace", str(ws))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("越出", result.stderr)

    def test_convert_patch_quoted_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            changes = root / "changes.diff"
            changes.write_text(
                'diff -ruN "/p/a b.py" "/w/a b.py"\n'
                '--- "/p/a b.py"\t2026-01-01 00:00:00.000000000 +0000\n'
                '+++ "/w/a b.py"\t2026-01-01 00:00:00.000000000 +0000\n'
                "@@ -1 +1 @@\n-x\n+y\n",
                encoding="utf-8",
            )
            files, changed, patch = collect_runs.convert_patch(changes, root / "out.patch", "/w")
            self.assertEqual(files, ["a b.py"])
            self.assertEqual(changed, 2)
            target = root / "target"
            target.mkdir()
            (target / "a b.py").write_text("x\n", encoding="utf-8")
            applied = helpers.run(["git", "apply", "-p1", str(patch)], cwd=target)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertEqual((target / "a b.py").read_text(encoding="utf-8"), "y\n")

    def test_convert_patch_deletes_file_named_1970(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            (a / "notes-1970-x").write_text("old", encoding="utf-8")
            diff = helpers.run(["diff", "-ruN", str(a), str(b)])
            changes = root / "changes.diff"
            changes.write_text(diff.stdout, encoding="utf-8")
            files, changed, patch = collect_runs.convert_patch(changes, root / "out.patch", str(b))
            self.assertEqual(files, ["notes-1970-x"])
            target = root / "target"
            shutil.copytree(a, target)
            applied = helpers.run(["git", "apply", "-p1", str(patch)], cwd=target)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertFalse((target / "notes-1970-x").exists())

    def test_scan_release_json_escape_is_not_email(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "x.json"
            p.write_text(json.dumps({"s": "x" + "\n" + "@real.decorator"}), encoding="utf-8")
            result = helpers.python("scan_release.py", tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_container_runner_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp) / "ws"
            run = pathlib.Path(tmp) / "run"
            ws.mkdir()
            run.mkdir()
            result = helpers.run(
                ["bash", str(helpers.SCRIPTS / "runners" / "container-codex.sh")],
                env={
                    "WORKSPACE": str(ws),
                    "RUN_DIR": str(run),
                    "PROMPT": "hi",
                    "BENCH_CONTAINER_DRY_RUN": "1",
                },
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--read-only", result.stdout)
            self.assertIn("--user", result.stdout)
            self.assertIn("--cap-drop", result.stdout)
            self.assertIn("/workspace", result.stdout)

    def test_check_leaks_rejects_pycache(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            cache = task / "public" / "__pycache__"
            cache.mkdir()
            (cache / "x.pyc").write_bytes(b"x")
            result = helpers.python("check_leaks.py", str(task))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("禁止", result.stdout + result.stderr)

    def test_make_repo_accepts_relative_dest(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = helpers.run(
                ["bash", str(helpers.ROOT / "examples" / "duration-cli" / "make_repo.sh"), "relative-demo"],
                cwd=tmp,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            repo = pathlib.Path(tmp) / "relative-demo"
            self.assertTrue((repo / "duration_cli" / "parser.py").is_file())
            fixed = helpers.run(
                ["git", "-C", str(repo), "show", "fix:duration_cli/parser.py"],
            )
            self.assertEqual(fixed.returncode, 0, fixed.stderr)
            self.assertIn("finditer", fixed.stdout)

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
