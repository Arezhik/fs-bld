#!/usr/bin/env python3
"""Docs and CI checks for issues #85 and #67.

Reads repository files relative to the checkout root. Does not touch temp paths.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import verify  # noqa: E402

TRUNCATED_SHA = "a444e8468f61f8d1da071b1435113eedd87c585ffda6fe048380b7547b713a94"

EXISTING_DIFFERENCE = {
    "id": "truncated-cluster-regression",
    "issue": 86,
    "fixture": "test-ffmpeg-default.mkv prefix",
    "fixture_note": (
        "First 68884 bytes of blood-mkclean/test-corpus/test-ffmpeg-default.mkv. "
        "The cut falls inside the 6th Cluster."
    ),
    "fixture_sha256": TRUNCATED_SHA,
    "mode": "--regression",
    "c": {"exit_code": -6},
    "blood": {"exit_code": 0},
    "note": (
        "C writes Cluster and Segment sizes past EOF and aborts in EBML_ElementRender. "
        "Blood keeps only children that end at or before EOF, omits the CueTime 5000 "
        "CuePoint, and exits 0."
    ),
}

WINDOWS_EXAMPLES = [
    {"case": "--version, -h, or no arguments", "c": -1, "blood": 255},
    {"case": "missing source file", "c": -2, "blood": 254},
    {"case": "--doctype 99", "c": -8, "blood": 248},
]

LINUX_EXIT_PAIRS = ((-1, 255), (-2, 254), (-8, 248), (-6, 0), (0, 1), (1, 0))


def read_repo(relative: str) -> str:
    return (REPO / relative).read_text(encoding="utf-8")


class DocsAndCiTests(unittest.TestCase):
    def test_readme_documents_builds_workspace_and_commands(self) -> None:
        text = read_repo("README.md")
        self.assertIn("mkparts recording.mkv", text)
        self.assertIn("approaching full CLI parity", text)
        self.assertIn("build/mkparts/mkparts", text)
        self.assertIn("build/mkclean/mkclean", text)
        self.assertIn("workspace.blood", text)
        self.assertIn("blood-corec/", text)
        self.assertIn("blood-ebml2/", text)
        self.assertIn("blood-matroska2/", text)
        self.assertIn("blood-mkclean/", text)
        self.assertIn("`blood/`", text)
        self.assertNotIn("~v0.0.27", text)
        self.assertIn("exactly 0.0.27", text)
        self.assertIn("scripts/blood-test-all.sh", text)
        self.assertIn("scripts/verify.sh", text)
        self.assertIn("python3 -m unittest discover -s tests/unit", text)
        self.assertIn("scripts/mkclean_side_by_side.py", text)
        self.assertIn("--check-baselines", text)
        self.assertIn("--flags", text)
        self.assertIn("--regression", text)
        self.assertIn("separate temp copies", text)
        self.assertIn("docs/blood-known-differences.md", text)
        self.assertIn("(#38) is still open", text)
        self.assertIn("decoders are deferred (#47)", text)
        self.assertNotIn("full remux parity", text)

    def test_known_differences_markdown_keeps_truncation_and_adds_windows(self) -> None:
        text = read_repo("docs/blood-known-differences.md")
        self.assertIn("## Truncated input (issue #86)", text)
        self.assertIn(TRUNCATED_SHA, text)
        self.assertIn("## Windows exit codes (issue #67)", text)
        self.assertIn("signed 32-bit", text)
        self.assertIn("code + 256", text)
        self.assertIn("fold_exit", text)
        self.assertIn("blood-mkclean/pipeline.blood", text)
        self.assertIn("pub fn main() -> u8", text)
        self.assertIn("blood-mkclean/mkclean.blood", text)
        self.assertIn("0.0.27", text)
        self.assertIn("accepted", text)
        self.assertIn("$LASTEXITCODE", text)
        self.assertIn("On Linux both appear as 8-bit values", text)
        for example in WINDOWS_EXAMPLES:
            self.assertIn(str(example["c"]), text)
            self.assertIn(str(example["blood"]), text)
        self.assertIn("--version", text)
        self.assertIn("missing source file", text)
        self.assertIn("--doctype 99", text)

    def test_known_differences_json_is_windows_scoped(self) -> None:
        data = json.loads(read_repo("docs/blood-known-differences.json"))
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["source"], "docs/blood-known-differences.md")
        differences = data["differences"]
        self.assertEqual(len(differences), 2)
        self.assertEqual(differences[0], EXISTING_DIFFERENCE)
        entry = differences[1]
        self.assertEqual(entry["id"], "windows-exit-code-fold")
        self.assertEqual(entry["issue"], 67)
        self.assertEqual(entry["scope"], "windows")
        self.assertEqual(entry["platform"], "windows")
        self.assertEqual(entry["mode"], "windows")
        self.assertNotIn("fixture_sha256", entry)
        self.assertNotIn(entry["mode"], verify.MODES)
        self.assertEqual(entry["examples"], WINDOWS_EXAMPLES)
        self.assertEqual(entry["c"], {"platform": "windows"})
        self.assertEqual(entry["blood"], {"platform": "windows"})
        note = entry["note"]
        self.assertIn("fold_exit", note)
        self.assertIn("blood-mkclean/pipeline.blood", note)
        self.assertIn("pub fn main() -> u8", note)
        self.assertIn("blood-mkclean/mkclean.blood", note)
        self.assertIn("0.0.27", note)
        self.assertIn("code + 256", note)
        self.assertIn("Linux", note)
        self.assertIn("Windows", note)

    def test_windows_entry_does_not_suppress_linux_parity(self) -> None:
        manifest = verify.load_known_differences(REPO / "docs" / "blood-known-differences.json")
        differences = manifest["differences"]
        self.assertIsInstance(differences, list)
        windows_entries = [
            entry
            for entry in differences
            if isinstance(entry, dict) and (entry.get("scope") == "windows" or entry.get("platform") == "windows")
        ]
        self.assertEqual(len(windows_entries), 1)
        windows_only = {"schema_version": 1, "differences": windows_entries}
        shas = [TRUNCATED_SHA, "", "a" * 64, "None"]
        for mode in verify.MODES:
            for fixture in shas:
                for c_code, blood_code in LINUX_EXIT_PAIRS:
                    c_result = {"exit_code": c_code, "sha256": "c-out", "size": 10}
                    blood_result = {"exit_code": blood_code, "sha256": "b-out", "size": 11}
                    self.assertFalse(
                        verify.is_known_difference(windows_only, fixture, mode, c_result, blood_result)
                    )
                    if not (fixture == TRUNCATED_SHA and mode == "--regression" and c_code == -6 and blood_code == 0):
                        self.assertFalse(
                            verify.is_known_difference(manifest, fixture, mode, c_result, blood_result)
                        )
        self.assertTrue(
            verify.is_known_difference(
                manifest,
                TRUNCATED_SHA,
                "--regression",
                {"exit_code": -6, "sha256": "c-out", "size": 10},
                {"exit_code": 0, "sha256": "b-out", "size": 11},
            )
        )

    def test_harness_job_comment_covers_unit_tests(self) -> None:
        text = read_repo(".github/workflows/blood-test.yml")
        self.assertNotIn("Remux byte parity is still a stub", text)
        self.assertNotIn("Phase 1 remux", text)
        self.assertNotIn("mkclean_side_by_side", text)
        self.assertEqual(text.count("python3 -m unittest discover -s tests/unit -v"), 1)
        self.assertEqual(text.count("run: blood test\n"), 5)
        self.assertIn("working-directory: blood\n", text)
        self.assertIn("working-directory: blood-mkclean\n", text)
        self.assertIn("working-directory: blood-corec\n", text)
        self.assertIn("working-directory: blood-ebml2\n", text)
        self.assertIn("working-directory: blood-matroska2\n", text)
        lines = text.splitlines()
        index = next(i for i, line in enumerate(lines) if line == "  test-harness:")
        comments: list[str] = []
        cursor = index - 1
        while cursor >= 0 and lines[cursor].strip() == "":
            cursor -= 1
        while cursor >= 0 and lines[cursor].lstrip().startswith("#"):
            comments.append(lines[cursor].split("#", 1)[1].strip())
            cursor -= 1
        comments.reverse()
        comment = " ".join(comments)
        self.assertIn("all Python unit tests", comment)
        self.assertIn("tests/unit", comment)
        self.assertNotIn("stub", comment.lower())


if __name__ == "__main__":
    unittest.main()
