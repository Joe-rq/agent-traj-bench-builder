import pathlib
import shutil
import tempfile
import unittest

import helpers


class ConfigTest(unittest.TestCase):
    def test_init_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = pathlib.Path(tmp) / "ws"
            result = helpers.python("init_workspace.py", "--dest", str(dest))
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("bench.toml", ".gitignore", "index", "candidates", "batch", "batch/runs"):
                self.assertTrue((dest / name).exists(), name)
            self.assertIn("[scan.claude]", (dest / "bench.toml").read_text(encoding="utf-8"))

    def test_paths_resolve_relative_to_bench_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp) / "ws"
            ws.mkdir()
            (ws / "bench.toml").write_text(
                '[workspace]\nbatch = "tasks"\n\n[scan.claude]\nroot = "sessions"\n',
                encoding="utf-8",
            )
            (ws / "sessions").mkdir()
            result = helpers.run(
                [helpers.PY, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import _config; "
                 "c=_config.load(sys.argv[2], require=True); "
                 "print(c.path('batch')); print(c.scan_path('claude','root')); print(c.get('agent.runner'))",
                 str(helpers.SCRIPTS), str(ws)]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.strip().splitlines()
            self.assertEqual(pathlib.Path(lines[0]).resolve(), (ws / "tasks").resolve())
            self.assertEqual(pathlib.Path(lines[1]).resolve(), (ws / "sessions").resolve())
            self.assertEqual(lines[2], "codex")

    def test_missing_config_required_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "bench.toml").unlink(missing_ok=True)
            result = helpers.run(
                [helpers.PY, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import _config; "
                 "_config.load(sys.argv[2], require=True)", str(helpers.SCRIPTS), tmp]
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("找不到 bench.toml", result.stderr)

    def test_init_then_scan_synthetic(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp) / "ws"
            root = helpers.ROOT / "examples" / "sessions"
            result = helpers.python("init_workspace.py", "--dest", str(ws), "--claude-root", str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            scan = helpers.python("scan_claude.py", "--workspace", str(ws))
            self.assertEqual(scan.returncode, 0, scan.stderr)
            rows = (ws / "index" / "claude_sessions.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), 1)

    def test_relocated_paths_still_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = helpers.copy_example_workspace(pathlib.Path(tmp) / "ws")
            alt = ws / "alt" / "batch"
            alt.mkdir(parents=True)
            shutil.move(str(ws / "batch" / "01-duration-cli"), str(alt / "01-duration-cli"))
            (ws / "batch").rmdir()
            bench = ws / "bench.toml"
            text = bench.read_text(encoding="utf-8")
            for old, new in (
                ('index = "index"', 'index = "alt/index"'),
                ('batch = "batch"', 'batch = "alt/batch"'),
                ('runs = "batch/runs"', 'runs = "alt/batch/runs"'),
                ('validation = "validation"', 'validation = "alt/validation"'),
                ('release = "release"', 'release = "alt/release"'),
            ):
                text = text.replace(old, new)
            bench.write_text(text, encoding="utf-8")
            result = helpers.bash("selfcheck.sh", "--workspace", str(ws))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("selfcheck 通过", result.stdout)


if __name__ == "__main__":
    unittest.main()
