import json
import pathlib
import tempfile
import unittest

import helpers


class ScanTest(unittest.TestCase):
    def test_scan_synthetic_claude_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "index" / "claude.jsonl"
            result = helpers.python(
                "scan_claude.py",
                "--root", str(helpers.ROOT / "examples" / "sessions"),
                "--out", str(out),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["schema"], 1)
            self.assertEqual(row["source"], "claude")
            self.assertEqual(row["session"], "11111111-1111-4111-8111-111111111111")
            self.assertEqual(row["n_user_corrections"], 1)
            self.assertEqual(row["cwd"], "/workspace/duration-cli")
            self.assertIn("还是不行", row["correction_samples"][0])

    def test_dump_session(self):
        path = helpers.ROOT / "examples" / "sessions" / "11111111-1111-4111-8111-111111111111.jsonl"
        result = helpers.python("dump_session.py", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("USER", result.stdout)
        self.assertIn("还是不行", result.stdout)
        self.assertIn("AI", result.stdout)

    def test_scan_skips_missing_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "oc.jsonl"
            result = helpers.python("scan_opencode.py", "--db", str(pathlib.Path(tmp) / "missing.db"), "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("skipped", result.stdout)

            out2 = pathlib.Path(tmp) / "codex.jsonl"
            result2 = helpers.python(
                "scan_codex.py", "--root", str(pathlib.Path(tmp) / "nope"), "--out", str(out2)
            )
            self.assertEqual(result2.returncode, 0, result2.stderr)
            self.assertIn("skipped", result2.stdout)


if __name__ == "__main__":
    unittest.main()
