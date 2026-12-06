import json
import pathlib
import tempfile
import unittest

import helpers


class GateTest(unittest.TestCase):
    def test_verify_meta_example(self):
        result = helpers.python(
            "verify_meta.py",
            str(helpers.ROOT / "examples" / "workspace" / "batch" / "01-duration-cli"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_verify_meta_rejects_missing_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            meta = json.loads((task / "meta.json").read_text(encoding="utf-8"))
            meta["assertion_map"].pop()
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("verify_meta.py", str(task))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("没有映射", result.stderr)

    def test_verify_meta_rejects_wrong_expect(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            meta = json.loads((task / "meta.json").read_text(encoding="utf-8"))
            meta["verifier"]["expect"]["hidden"]["ran"] = 4
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            # 期望数与 hidden 数量无关；verify_meta 只校验字段合法，实际数量由 verifier 核对。
            # 这里改成非法类型来触发 schema 错误。
            meta["verifier"]["expect"]["hidden"]["ran"] = "four"
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("verify_meta.py", str(task))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("非负整数", result.stderr)

    def test_verify_meta_rejects_missing_license(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            meta = json.loads((task / "meta.json").read_text(encoding="utf-8"))
            meta["source"].pop("license")
            (task / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            result = helpers.python("verify_meta.py", str(task))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("source.license", result.stderr)

    def test_check_leaks_structural(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            self.assertEqual(helpers.python("check_leaks.py", str(task)).returncode, 0)
            (task / "public" / ".git").mkdir()
            result = helpers.python("check_leaks.py", str(task))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("禁止的目录", result.stdout + result.stderr)

    def test_fingerprint_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = helpers.copy_example_task(pathlib.Path(tmp))
            first = helpers.python("task_fingerprint.py", str(task))
            self.assertEqual(first.returncode, 0, first.stderr)
            with (task / "TASK.md").open("a", encoding="utf-8") as fh:
                fh.write("\n补充一行。\n")
            second = helpers.python("task_fingerprint.py", str(task))
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertNotEqual(first.stdout.strip(), second.stdout.strip())

    def test_selfcheck_example(self):
        result = helpers.bash(
            "selfcheck.sh", "--workspace", str(helpers.ROOT / "examples" / "workspace")
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("selfcheck 通过", result.stdout)


if __name__ == "__main__":
    unittest.main()
