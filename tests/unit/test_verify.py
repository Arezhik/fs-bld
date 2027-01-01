#!/usr/bin/env python3
"""Unit tests for the unified verification gate."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import verify  # noqa: E402

STAGES = [
    "blood-version",
    "blood-check",
    "blood-test-all",
    "ctest-parity",
    "side-by-side",
    "portability",
]

CTEST_OK = (
    "    Start 1: corec_parity_test\n"
    "1/2 Test #1: corec_parity_test ................   Passed\n"
    "    Start 2: ebml2_parity_test\n"
    "2/2 Test #2: ebml2_parity_test ................   Passed\n"
    "100% tests passed, 0 tests failed out of 2\n"
)

MODES = [
    "--regression",
    "--regression --optimize",
    "--regression --remux",
    "--regression --keep-cues",
    "--regression --live",
    "--regression --unsafe",
]


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=check,
    )


def make_repo() -> tuple[tempfile.TemporaryDirectory[str], Path]:
    directory = tempfile.TemporaryDirectory(prefix="verify-repo-")
    root = Path(directory.name)
    git(root, "init")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    (root / "docs").mkdir()
    (root / "docs" / "blood-known-differences.json").write_text(
        json.dumps({"schema_version": 1, "differences": []}),
        encoding="utf-8",
    )
    (root / "tracked.txt").write_text("base\n", encoding="utf-8")
    (root / "build" / "dev").mkdir(parents=True)
    (root / "build" / "dev" / "mkclean").mkdir()
    c_bin = root / "build" / "dev" / "mkclean" / "mkclean"
    c_bin.write_text("c\n", encoding="utf-8")
    blood_bin = root / "blood-mkclean-bin"
    blood_bin.write_text("b\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "init")
    return directory, root


class Runner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fail_stage: str | None = None
        self.missing: str | None = None
        self.timeout_stage: str | None = None
        self.ctest_stdout = CTEST_OK
        self.ctest_code = 0
        self.version_text = "blood 0.0.27\n"
        self.focus_stdout = "passed=2 failed=0\n"
        self.focus_code = 0
        self.test_all_stdout = "PASS .: passed=1 failed=0\nSUMMARY: passed_runs=1 failed_runs=0\n"
        self.test_all_code = 0
        self.side_cases: list[dict[str, object]] = []
        self.side_code: int | None = None
        self.port_code = 0
        self.port_stdout = ""
        self.check_code = 0
        self.check_stdout = "ok\n"

    def __call__(self, cmd: list[str], cwd: Path, timeout: float, env: dict[str, str] | None = None):
        del cwd, timeout, env
        self.calls.append(list(cmd))
        joined = " ".join(cmd)
        stage = self._stage(cmd, joined)
        if self.missing and self.missing == stage:
            raise FileNotFoundError(cmd[0])
        if self.timeout_stage and self.timeout_stage == stage:
            raise subprocess.TimeoutExpired(cmd, 1)
        code = 0
        stdout = ""
        if stage == "blood-version":
            stdout = self.version_text
            code = 0 if "0.0.27" in self.version_text else 1
        elif stage == "blood-check":
            stdout = self.check_stdout
            code = self.check_code
        elif stage == "blood-test-all":
            stdout = self.test_all_stdout
            code = self.test_all_code
        elif stage == "ctest-parity":
            stdout = self.ctest_stdout
            code = self.ctest_code
        elif stage == "side-by-side":
            ok = not self.side_cases
            stdout = json.dumps({"ok": ok, "cases": self.side_cases})
            code = 0 if self.side_code is None else self.side_code
            if self.side_code is None:
                code = 0 if ok else 1
        elif stage == "portability":
            stdout = self.port_stdout
            code = self.port_code
        elif stage == "focus":
            stdout = self.focus_stdout
            code = self.focus_code
        elif stage == "blood-build":
            stdout = "built\n"
            code = 0
        if self.fail_stage and self.fail_stage == stage and stage not in {"side-by-side", "ctest-parity"}:
            code = 1
            stdout = stdout or f"{stage} failed\n"
        return subprocess.CompletedProcess(cmd, code, stdout.encode(), b"")

    def _stage(self, cmd: list[str], joined: str) -> str:
        if "portability_check.py" in joined:
            return "portability"
        if "mkclean_side_by_side.py" in joined:
            return "side-by-side"
        if "blood-test-all.sh" in joined:
            return "blood-test-all"
        if "ctest" in cmd:
            return "ctest-parity"
        if "blood" in cmd and "check" in cmd:
            return "blood-check"
        if "blood" in cmd and "version" in cmd:
            return "blood-version"
        if "blood" in cmd and "build" in cmd:
            return "blood-build"
        if "blood" in cmd and "test" in cmd:
            return "focus"
        return "other"


def invoke(args: list[str], runner: Runner | None = None) -> tuple[int, str, str]:
    stdout = StringIO()
    stderr = StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        if runner is None:
            code = verify.main(args)
        else:
            with patch.object(verify, "run_argv", side_effect=runner):
                code = verify.main(args)
    return code, stdout.getvalue(), stderr.getvalue()


class KnownDifferenceTests(unittest.TestCase):
    def test_match_and_unlisted(self) -> None:
        manifest = {
            "schema_version": 1,
            "differences": [
                {
                    "id": "truncated-cluster-regression",
                    "fixture_sha256": "abc",
                    "mode": "--regression",
                    "c": {"exit_code": -6},
                    "blood": {"exit_code": 0},
                }
            ],
        }
        loaded = verify.load_known_differences_from_obj(manifest)
        self.assertTrue(
            verify.is_known_difference(
                loaded,
                "abc",
                "--regression",
                {"exit_code": -6, "sha256": "c-out"},
                {"exit_code": 0, "sha256": "b-out"},
            )
        )
        self.assertFalse(
            verify.is_known_difference(
                loaded,
                "abc",
                "--regression",
                {"exit_code": -6},
                {"exit_code": 1},
            )
        )
        self.assertFalse(
            verify.is_known_difference(
                loaded,
                "other",
                "--regression",
                {"exit_code": -6},
                {"exit_code": 0},
            )
        )
        self.assertFalse(
            verify.is_known_difference(
                loaded,
                "abc",
                "--regression --remux",
                {"exit_code": -6},
                {"exit_code": 0},
            )
        )


class GateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp, self.repo = make_repo()
        self.c_bin = self.repo / "build" / "dev" / "mkclean" / "mkclean"
        self.blood_bin = self.repo / "blood-mkclean-bin"
        self.base_args = [
            "--repo",
            str(self.repo),
            "--c-bin",
            str(self.c_bin),
            "--blood-bin",
            str(self.blood_bin),
            "--c-build-dir",
            str(self.repo / "build" / "dev"),
        ]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_all_pass_prints_stages_and_writes_receipt(self) -> None:
        runner = Runner()
        code, out, err = invoke(self.base_args, runner)
        self.assertEqual(code, 0, out + err)
        self.assertIn("VERIFY_GATE: PASS", out)
        for stage in STAGES:
            self.assertIn(f"PASS {stage} ", out)
        flags = [token for cmd in runner.calls for token in cmd if token.startswith("--flags=")]
        self.assertEqual(flags, [f"--flags={mode}" for mode in MODES])
        receipt = verify.receipt_path(self.repo)
        self.assertTrue(receipt.is_file(), receipt)
        payload = json.loads(receipt.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema_version"], 1)
        self.assertTrue(payload["full_gate"])
        self.assertTrue(payload["passed"])
        self.assertEqual(payload["fingerprint"], verify.compute_fingerprint(self.repo))
        self.assertEqual([item["name"] for item in payload["stages"]], STAGES)
        self.assertIn("duration_s", payload)
        self.assertIn("timestamp", payload)
        check, _, check_err = invoke(["--repo", str(self.repo), "--check-receipt"])
        self.assertEqual(check, 0, check_err)

    def test_each_stage_failure(self) -> None:
        for stage in STAGES:
            runner = Runner()
            if stage == "blood-version":
                runner.version_text = "blood 0.0.26\n"
                code, out, err = invoke(self.base_args, runner)
                self.assertEqual(code, 2, out + err)
            elif stage == "ctest-parity":
                runner.ctest_code = 1
                runner.ctest_stdout = "The following tests FAILED:\n\t  1 - corec_parity_test\n"
                code, out, err = invoke(self.base_args, runner)
                self.assertEqual(code, 1, out + err)
            elif stage == "side-by-side":
                runner.side_cases = [
                    {
                        "fixture": "sample.mkv",
                        "fixture_sha256": "unlisted",
                        "mode": "--regression",
                        "c": {"exit_code": 0, "sha256": "aaa"},
                        "blood": {"exit_code": 0, "sha256": "bbb"},
                    }
                ]
                code, out, err = invoke(self.base_args, runner)
                self.assertEqual(code, 1, out + err)
            else:
                runner.fail_stage = stage
                code, out, err = invoke(self.base_args, runner)
                self.assertEqual(code, 1, out + err)
            self.assertIn(f"FAIL {stage} ", out)
            self.assertIn("VERIFY_GATE: FAIL", out)
            self.assertNotIn("VERIFY_GATE: PASS", out)

    def test_missing_blood_is_setup_error(self) -> None:
        env = os.environ.copy()
        env["PATH"] = "/usr/bin:/bin"
        env["HOME"] = str(self.repo / "empty-home")
        (self.repo / "empty-home").mkdir()
        proc = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "verify.py"), "--repo", str(self.repo)],
            text=True,
            capture_output=True,
            check=False,
            env=env,
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("VERIFY_GATE: FAIL", proc.stdout)

    def test_zero_ctest_matches_and_malformed_output(self) -> None:
        zero = Runner()
        zero.ctest_stdout = "No tests were found!!!\n"
        zero.ctest_code = 0
        code, out, err = invoke(self.base_args, zero)
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL ctest-parity ", out)

        malformed = Runner()
        malformed.ctest_stdout = "not a ctest log\n"
        malformed.ctest_code = 0
        code, out, err = invoke(self.base_args, malformed)
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL ctest-parity ", out)

        empty_all = Runner()
        empty_all.test_all_stdout = "hello\n"
        empty_all.test_all_code = 0
        code, out, err = invoke(self.base_args, empty_all)
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL blood-test-all ", out)

    def test_timeout_fails_stage(self) -> None:
        runner = Runner()
        runner.timeout_stage = "blood-test-all"
        code, out, err = invoke(self.base_args, runner)
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL blood-test-all ", out)
        self.assertIn("VERIFY_GATE: FAIL", out)

    def test_known_difference_passes_and_unlisted_fails(self) -> None:
        case = {
            "fixture": "truncated.mkv",
            "fixture_sha256": "abc",
            "mode": "--regression",
            "c": {"exit_code": -6, "sha256": "c-file"},
            "blood": {"exit_code": 0, "sha256": "b-file"},
        }
        manifest = {
            "schema_version": 1,
            "differences": [
                {
                    "id": "truncated-cluster-regression",
                    "fixture_sha256": "abc",
                    "mode": "--regression",
                    "c": {"exit_code": -6},
                    "blood": {"exit_code": 0},
                }
            ],
        }
        (self.repo / "docs" / "blood-known-differences.json").write_text(
            json.dumps(manifest),
            encoding="utf-8",
        )
        runner = Runner()
        runner.side_cases = [case]
        code, out, err = invoke(self.base_args, runner)
        self.assertEqual(code, 0, out + err)
        self.assertIn("PASS side-by-side ", out)

        runner = Runner()
        other = dict(case)
        other["fixture_sha256"] = "not-listed"
        runner.side_cases = [other]
        code, out, err = invoke(self.base_args, runner)
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL side-by-side ", out)

    def test_receipt_invalid_after_edit_and_focus_does_not_satisfy(self) -> None:
        runner = Runner()
        code, out, err = invoke(self.base_args, runner)
        self.assertEqual(code, 0, out + err)
        (self.repo / "tracked.txt").write_text("edited\n", encoding="utf-8")
        check, check_out, check_err = invoke(["--repo", str(self.repo), "--check-receipt"])
        self.assertNotEqual(check, 0, check_out + check_err)
        self.assertFalse(verify.receipt_path(self.repo).samefile(self.repo / "tracked.txt"))

        focus_repo_dir, focus_repo = make_repo()
        try:
            (focus_repo / "blood-corec").mkdir()
            focus_runner = Runner()
            code, out, err = invoke(
                ["--repo", str(focus_repo), "--focus", "blood-corec", "-k", "array"],
                focus_runner,
            )
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("VERIFY_GATE: PASS", out)
            self.assertFalse(verify.receipt_path(focus_repo).exists())
            check, _, _ = invoke(["--repo", str(focus_repo), "--check-receipt"])
            self.assertNotEqual(check, 0)
            joined = " ".join(" ".join(cmd) for cmd in focus_runner.calls)
            self.assertIn("blood test -k array", joined.replace("  ", " "))
            self.assertNotIn("blood-test-all", joined)
        finally:
            focus_repo_dir.cleanup()

    def test_focus_zero_matches_and_focus_failure(self) -> None:
        (self.repo / "blood-corec").mkdir()
        runner = Runner()
        runner.focus_stdout = "passed=0 failed=0\n"
        runner.focus_code = 0
        code, out, err = invoke(
            ["--repo", str(self.repo), "--focus", "blood-corec", "-k", "missing"],
            runner,
        )
        self.assertEqual(code, 1, out + err)
        self.assertFalse(verify.receipt_path(self.repo).exists())

        runner.focus_stdout = "passed=1 failed=1\n"
        runner.focus_code = 1
        code, out, err = invoke(
            ["--repo", str(self.repo), "--focus", "blood-corec", "-k", "array"],
            runner,
        )
        self.assertEqual(code, 1, out + err)

    def test_missing_cbuild_is_setup_error(self) -> None:
        runner = Runner()
        code, out, err = invoke(
            ["--repo", str(self.repo), "--c-bin", str(self.c_bin), "--blood-bin", str(self.blood_bin)],
            runner,
        )
        # build/dev exists in the fixture, so point at a repo without a build and without the phase2 tree.
        isolated = tempfile.TemporaryDirectory(prefix="verify-nobuild-")
        try:
            root = Path(isolated.name)
            git(root, "init")
            git(root, "config", "user.email", "t@example.com")
            git(root, "config", "user.name", "t")
            (root / "docs").mkdir()
            (root / "docs" / "blood-known-differences.json").write_text("{}\n", encoding="utf-8")
            (root / "tracked.txt").write_text("x\n", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-m", "init")
            with patch.object(verify, "CBUILD_CANDIDATES", ()):
                code, out, err = invoke(
                    [
                        "--repo",
                        str(root),
                        "--c-bin",
                        str(self.c_bin),
                        "--blood-bin",
                        str(self.blood_bin),
                    ],
                    runner,
                )
            self.assertEqual(code, 2, out + err)
            self.assertIn("FAIL ctest-parity ", out)
        finally:
            isolated.cleanup()

    def test_json_report(self) -> None:
        runner = Runner()
        code, out, err = invoke([*self.base_args, "--json"], runner)
        self.assertEqual(code, 0, out + err)
        payload = json.loads(out)
        self.assertTrue(payload["passed"])
        self.assertEqual([item["name"] for item in payload["stages"]], STAGES)

    def test_executables_and_wrapper(self) -> None:
        verify_py = REPO / "scripts" / "verify.py"
        verify_sh = REPO / "scripts" / "verify.sh"
        self.assertTrue(verify_py.stat().st_mode & stat.S_IXUSR)
        self.assertTrue(verify_sh.stat().st_mode & stat.S_IXUSR)
        text = verify_sh.read_text(encoding="utf-8")
        self.assertIn("set -euo pipefail", text)
        self.assertIn('exec python3 "$(dirname "$0")/verify.py"', text)

    def test_load_known_differences_file(self) -> None:
        path = self.repo / "docs" / "blood-known-differences.json"
        loaded = verify.load_known_differences(path)
        self.assertIn("differences", loaded)


if __name__ == "__main__":
    unittest.main()
