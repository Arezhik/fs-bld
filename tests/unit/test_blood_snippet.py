#!/usr/bin/env python3
"""CLI tests for scripts/blood_snippet.py."""
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SNIPPET = ROOT / "scripts" / "blood_snippet.py"


def run_snippet(args, stdin=None):
    return subprocess.run(
        [sys.executable, str(SNIPPET), *args],
        input=stdin,
        text=True,
        capture_output=True,
        check=False,
    )


class BloodSnippetTests(unittest.TestCase):
    def test_executable_bit(self):
        mode = SNIPPET.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR)

    def test_valid_snippet_and_cleanup(self):
        proc = run_snippet(
            ["--json", "--mode", "snippet"],
            stdin="pub fn main() -> u8 { 0 }\n",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["mode"], "snippet")
        self.assertTrue(data["cleaned"])
        self.assertFalse(Path(data["temp_dir"]).exists())

    def test_invalid_snippet_cleans_up(self):
        proc = run_snippet(
            ["--json", "--mode", "snippet"],
            stdin="pub fn main( {\n",
        )
        self.assertNotEqual(proc.returncode, 0)
        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "fail")
        self.assertTrue(data["cleaned"])
        self.assertFalse(Path(data["temp_dir"]).exists())

    def test_needs_clause_on_test_is_rejected_and_cleaned(self):
        source = 'test "bad" needs { std.sys.Fs } {\n    assert true\n}\n'
        with tempfile.TemporaryDirectory(prefix="blood-snippet-file-") as tmp:
            path = Path(tmp) / "bad.blood"
            path.write_text(source, encoding="utf-8")
            proc = run_snippet(["--json", "--mode", "test", "--file", str(path)])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("needs", proc.stderr)
        self.assertIn("0.0.27", proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "fail")
        self.assertEqual(data["mode"], "test")
        self.assertTrue(data["cleaned"])
        self.assertFalse(Path(data["temp_dir"]).exists())

    def test_valid_test_mode(self):
        source = 'test "ok" {\n    assert true\n}\n'
        proc = run_snippet(["--json", "--mode", "test"], stdin=source)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "ok")
        self.assertFalse(Path(data["temp_dir"]).exists())


if __name__ == "__main__":
    unittest.main()
