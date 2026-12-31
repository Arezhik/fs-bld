#!/usr/bin/env python3
"""Hook tests for scripts/tdd_guard.py."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "scripts" / "tdd_guard.py"


def run_guard(event=None, stdin_raw=None):
    if stdin_raw is None:
        stdin_raw = json.dumps(event)
    return subprocess.run(
        [sys.executable, str(GUARD)],
        input=stdin_raw,
        text=True,
        capture_output=True,
        check=False,
    )


class TddGuardTests(unittest.TestCase):
    def test_file_path_key_is_honored(self):
        with tempfile.TemporaryDirectory(prefix="blood-corec-") as tmp:
            target = Path(tmp) / "lib.blood"
            target.write_text("fn existing() {}\n", encoding="utf-8")
            ignored = Path(tmp) / "note.txt"
            blocked = run_guard(
                {
                    "tool_name": "search_replace",
                    "tool_input": {
                        "path": str(ignored),
                        "file_path": str(target),
                        "new_string": "fn added() {}\n",
                    },
                }
            )
            self.assertEqual(blocked.returncode, 2, blocked.stderr)
            self.assertIn("TDD GUARD", blocked.stderr)

            allowed = run_guard(
                {
                    "tool_name": "search_replace",
                    "tool_input": {
                        "path": str(target),
                        "file_path": str(ignored),
                        "new_string": "fn added() {}\n",
                    },
                }
            )
            self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_fn_edit_blocked_when_file_has_no_tests(self):
        with tempfile.TemporaryDirectory(prefix="blood-ebml2-") as tmp:
            target = Path(tmp) / "lib.blood"
            target.write_text("fn existing() {}\n", encoding="utf-8")
            proc = run_guard(
                {
                    "tool_name": "search_replace",
                    "tool_input": {
                        "file_path": str(target),
                        "new_string": "fn added() { return 1 }\n",
                    },
                }
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("Write the test first", proc.stderr)

    def test_fn_edit_allowed_when_file_already_has_tests(self):
        with tempfile.TemporaryDirectory(prefix="blood-matroska2-") as tmp:
            target = Path(tmp) / "lib.blood"
            target.write_text(
                "test already_here {\n}\nfn existing() {}\n", encoding="utf-8"
            )
            proc = run_guard(
                {
                    "tool_name": "search_replace",
                    "tool_input": {
                        "file_path": str(target),
                        "new_string": "fn added() { return 1 }\n",
                    },
                }
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_edit_adding_a_test_is_allowed(self):
        with tempfile.TemporaryDirectory(prefix="blood-mkclean-") as tmp:
            target = Path(tmp) / "lib.blood"
            target.write_text("fn existing() {}\n", encoding="utf-8")
            proc = run_guard(
                {
                    "tool_name": "search_replace",
                    "tool_input": {
                        "file_path": str(target),
                        "new_string": "test new_case {\n}\nfn added() {}\n",
                    },
                }
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_write_of_new_file_is_judged_by_content(self):
        missing = "/tmp/blood-corec-tdd-guard-missing/new.blood"
        blocked = run_guard(
            {
                "tool_name": "write",
                "tool_input": {
                    "file_path": missing,
                    "content": "fn added() {}\n",
                },
            }
        )
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        allowed = run_guard(
            {
                "tool_name": "write",
                "tool_input": {
                    "file_path": missing,
                    "content": "test new_case {\n}\nfn added() {}\n",
                },
            }
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_path_key_blocks_with_exit_two(self):
        proc = run_guard(
            {
                "tool_name": "write",
                "tool_input": {
                    "path": "blood-matroska2/src/cluster.blood",
                    "content": "fn read_cluster() -> int { return 1 }\n",
                },
            }
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("TDD GUARD", proc.stderr)

    def test_malformed_json_exits_zero(self):
        proc = run_guard(stdin_raw="{not json")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")


if __name__ == "__main__":
    unittest.main()
