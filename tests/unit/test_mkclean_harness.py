#!/usr/bin/env python3
"""Unit tests for the mkclean side-by-side harness and the Blood TDD guard."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import mkclean_side_by_side as sbs  # noqa: E402


GUARD = REPO / "scripts" / "tdd_guard.py"
FAKE_TOOL = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os
    import sys
    from pathlib import Path

    args = sys.argv[1:]
    if not args or args[0] in ("--help", "-h", "--version"):
        sys.stderr.write("mkclean v0.10.0, Copyright (c) 2010-2020 Matroska Foundation\\r\\n")
        if args and args[0] in ("--help", "-h"):
            sys.stderr.write("Usage: mkclean [options] <matroska_src>\\r\\n")
        raise SystemExit(255)

    positionals = [tok for tok in args if not tok.startswith("-")]
    src = Path(positionals[-1])
    if not src.is_absolute():
        src = Path.cwd() / src
    dst = src.parent / ("clean." + src.name)
    marker = os.environ["FAKE_MARKER"].encode()
    mode = int(os.environ["FAKE_MODE"], 8)
    dst.write_bytes(src.read_bytes() + marker)
    os.chmod(dst, mode)
    sys.stderr.write("Progress 1/1: 100%\\r\\nFinished \\"" + str(dst.resolve()) + "\\"\\r\\n")
    raise SystemExit(int(os.environ.get("FAKE_EXIT", "0")))
    """
)


def write_fake(directory: Path, name: str) -> Path:
    path = directory / name
    path.write_text(FAKE_TOOL, encoding="utf-8")
    path.chmod(0o755)
    return path


def run_guard(path: str, content: str) -> subprocess.CompletedProcess[str]:
    event = {"tool_name": "write", "tool_input": {"path": path, "content": content}}
    return subprocess.run(
        [sys.executable, str(GUARD)],
        input=json.dumps(event),
        text=True,
        capture_output=True,
        check=False,
    )


class NormalizeTests(unittest.TestCase):
    def test_exit_code_folds_unsigned_onto_signed(self) -> None:
        self.assertEqual(sbs.normalize_exit(255), -1)
        self.assertEqual(sbs.normalize_exit(-1), -1)
        self.assertEqual(sbs.normalize_exit(254), -2)
        self.assertEqual(sbs.normalize_exit(-2), -2)
        self.assertEqual(sbs.normalize_exit(252), -4)
        self.assertEqual(sbs.normalize_exit(0), 0)
        self.assertEqual(sbs.normalize_exit(1), 1)
        self.assertEqual(sbs.normalize_exit(127), 127)
        self.assertEqual(sbs.normalize_exit(128), -128)
        self.assertEqual(sbs.normalize_exit(-128), -128)

    def test_mode_round_trip(self) -> None:
        self.assertEqual(sbs.format_mode(0o644), "0644")
        self.assertEqual(sbs.format_mode(0o600), "0600")
        self.assertEqual(sbs.parse_mode("0644"), 0o644)
        self.assertEqual(sbs.format_mode(None), "missing")
        self.assertIsNone(sbs.parse_mode(None))

    def test_flags_split(self) -> None:
        self.assertEqual(sbs.parse_flags("--regression"), ["--regression"])
        self.assertEqual(sbs.parse_flags("--regression --optimize"), ["--regression", "--optimize"])
        self.assertEqual(sbs.parse_flags(""), [])
        self.assertEqual(sbs.parse_flags("   "), [])

    def test_stderr_keeps_cr_and_rewrites_temp_paths(self) -> None:
        src = Path("/tmp/job123/in.mkv")
        dst = Path("/tmp/job123/clean.in.mkv")
        raw = (
            "Progress 1/2:  10%\rProgress 1/2: 100%\r\n"
            'open /tmp/job123/in.mkv -> /tmp/job123/clean.in.mkv\r\n'
        )
        got = sbs.normalize_stderr(raw, src, dst)
        self.assertIn("\r", got)
        self.assertNotIn("/tmp/job123", got)
        self.assertIn("<src>", got)
        self.assertIn("<dst>", got)
        self.assertIn("\r\n", got)

    def test_first_diff_offset_and_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            left = Path(temp) / "a"
            right = Path(temp) / "b"
            same = Path(temp) / "c"
            left.write_bytes(b"helloX")
            right.write_bytes(b"helloY")
            same.write_bytes(b"helloX")
            self.assertEqual(sbs.first_diff_offset_files(left, right), 5)
            self.assertIsNone(sbs.first_diff_offset_files(left, same))
            self.assertEqual(sbs.sha256_file(left), sbs.sha256_file(same))
            self.assertNotEqual(sbs.sha256_file(left), sbs.sha256_file(right))

    def test_fixture_filter_skips_clean_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "test-ffmpeg-default.mkv").write_bytes(b"a")
            (root / "clean.test-ffmpeg-default.mkv").write_bytes(b"b")
            (root / "notes.txt").write_text("x", encoding="utf-8")
            names = [path.name for path in sbs.iter_fixtures(root)]
            self.assertEqual(names, ["test-ffmpeg-default.mkv"])


class GuardTests(unittest.TestCase):
    def test_source_mentions_blood_matroska2(self) -> None:
        text = GUARD.read_text(encoding="utf-8")
        self.assertIn('"blood-matroska2" in path', text)

    def test_guard_blocks_blood_matroska2_code_without_a_test(self) -> None:
        proc = run_guard(
            "blood-matroska2/src/cluster.blood",
            "fn read_cluster() -> int { return 1 }\n",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("TDD GUARD", proc.stderr)

    def test_guard_allows_blood_matroska2_when_a_test_is_present(self) -> None:
        proc = run_guard(
            "blood-matroska2/src/cluster.blood",
            'fn read_cluster() -> int { return 1 }\ntest "reads" { assert true }\n',
        )
        self.assertEqual(proc.returncode, 0)

    def test_guard_ignores_unwatched_paths_and_non_blood_files(self) -> None:
        outside = run_guard("notes/readme.blood", "fn oops() {}\n")
        self.assertEqual(outside.returncode, 0)
        other = run_guard("blood-matroska2/src/cluster.c", "fn oops() {}\n")
        self.assertEqual(other.returncode, 0)

    def test_helper_confirms_the_watch(self) -> None:
        self.assertTrue(sbs.tdd_guard_watches_blood_matroska2(GUARD))


class SideBySideTests(unittest.TestCase):
    def test_matching_fakes_pass_and_preserve_cr(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            corpus = root / "corpus"
            corpus.mkdir()
            (corpus / "sample.mkv").write_bytes(b"mkv-bytes")
            c_bin = write_fake(root, "c-mkclean")
            blood_bin = write_fake(root, "blood-mkclean")
            env = os.environ.copy()
            env["FAKE_MARKER"] = "C"
            env["FAKE_MODE"] = "644"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO / "scripts" / "mkclean_side_by_side.py"),
                    "--c-bin",
                    str(c_bin),
                    "--blood-bin",
                    str(blood_bin),
                    "--corpus-dir",
                    str(corpus),
                ],
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("OK sample.mkv", proc.stdout)
            previous_marker = os.environ.get("FAKE_MARKER")
            previous_mode = os.environ.get("FAKE_MODE")
            os.environ["FAKE_MARKER"] = "C"
            os.environ["FAKE_MODE"] = "644"
            try:
                run = sbs.execute(c_bin, ["--regression"], corpus / "sample.mkv")
            finally:
                if previous_marker is None:
                    os.environ.pop("FAKE_MARKER", None)
                else:
                    os.environ["FAKE_MARKER"] = previous_marker
                if previous_mode is None:
                    os.environ.pop("FAKE_MODE", None)
                else:
                    os.environ["FAKE_MODE"] = previous_mode
            self.assertIn("\r", run.stderr)
            self.assertNotIn(str(corpus), run.stderr)
            self.assertEqual(run.mode, 0o644)
            self.assertEqual(run.output_filename, "clean.sample.mkv")
            if run.output_path is not None:
                run.output_path.unlink()

    def test_byte_and_mode_mismatch_reports_offset(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            corpus = root / "corpus"
            corpus.mkdir()
            payload = b"mkv-bytes"
            (corpus / "sample.mkv").write_bytes(payload)
            c_bin = write_fake(root, "c-mkclean")
            blood_bin = write_fake(root, "blood-mkclean")
            # One process env cannot vary per child. Use two scripts.
            blood_text = FAKE_TOOL.replace(
                'os.environ["FAKE_MARKER"]', '"B"'
            ).replace('os.environ["FAKE_MODE"]', '"600"')
            blood_bin.write_text(blood_text, encoding="utf-8")
            blood_bin.chmod(0o755)
            env = os.environ.copy()
            env["FAKE_MARKER"] = "C"
            env["FAKE_MODE"] = "644"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO / "scripts" / "mkclean_side_by_side.py"),
                    "--c-bin",
                    str(c_bin),
                    "--blood-bin",
                    str(blood_bin),
                    "--corpus-dir",
                    str(corpus),
                ],
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("FAIL sample.mkv", proc.stdout)
            self.assertIn("mode: c=0644 blood=0600", proc.stdout)
            self.assertIn(f"first diff offset: {len(payload)}", proc.stdout)
            self.assertIn("sha256:", proc.stdout)

    def test_cli_only_matches_identical_fakes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            c_bin = write_fake(root, "c-mkclean")
            blood_bin = write_fake(root, "blood-mkclean")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO / "scripts" / "mkclean_side_by_side.py"),
                    "--cli-only",
                    "--c-bin",
                    str(c_bin),
                    "--blood-bin",
                    str(blood_bin),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            for name in ("no-args", "--help", "-h", "--version"):
                self.assertIn(f"OK {name}", proc.stdout)

    def test_record_and_check_baselines_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            corpus = root / "corpus"
            corpus.mkdir()
            (corpus / "sample.mkv").write_bytes(b"mkv-bytes")
            c_bin = write_fake(root, "c-mkclean")
            baselines = corpus / "baselines.json"
            env = os.environ.copy()
            env["FAKE_MARKER"] = "C"
            env["FAKE_MODE"] = "644"
            record = subprocess.run(
                [
                    sys.executable,
                    str(REPO / "scripts" / "mkclean_side_by_side.py"),
                    "--record-baselines",
                    "--c-bin",
                    str(c_bin),
                    "--corpus-dir",
                    str(corpus),
                    "--baselines",
                    str(baselines),
                ],
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )
            self.assertEqual(record.returncode, 0, record.stdout + record.stderr)
            payload = json.loads(baselines.read_text(encoding="utf-8"))
            self.assertEqual(payload["flags"], ["--regression"])
            self.assertEqual(payload["cases"][0]["input"], "sample.mkv")
            self.assertEqual(payload["cases"][0]["mode"], "0644")
            self.assertEqual(payload["cases"][0]["exit_code"], 0)
            self.assertIn("\r", payload["cases"][0]["stderr"])
            self.assertNotIn(str(corpus), payload["cases"][0]["stderr"])
            check = subprocess.run(
                [
                    sys.executable,
                    str(REPO / "scripts" / "mkclean_side_by_side.py"),
                    "--check-baselines",
                    "--c-bin",
                    str(c_bin),
                    "--corpus-dir",
                    str(corpus),
                    "--baselines",
                    str(baselines),
                ],
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
            self.assertIn("BASELINES OK", check.stdout)
            produced = corpus / "clean.sample.mkv"
            if produced.exists():
                self.assertEqual(stat.S_IMODE(produced.stat().st_mode), 0o644)


if __name__ == "__main__":
    unittest.main(verbosity=2)
