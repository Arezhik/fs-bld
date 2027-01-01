#!/usr/bin/env python3
"""Unit tests for the CENCOM Windows verification runner."""

from __future__ import annotations

import json
import os
import platform
import re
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

import windows_check  # noqa: E402


PASS_SUMMARY = "listed=1 picked=1 executed=1 passed=4 failed=0 skipped=1 refused=0\n"
FAIL_SUMMARY = "listed=1 picked=1 executed=1 passed=1 failed=2 skipped=3 refused=0\n"


def write_fake_blood(directory: Path, body: str) -> Path:
    path = directory / "fake-blood.py"
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def package(repo: Path, name: str, manifest: str = "Blood.toml") -> None:
    folder = repo / name
    folder.mkdir(parents=True)
    (folder / manifest).write_text("name = \"fixture\"\n", encoding="utf-8")


def invoke(args: list[str]) -> tuple[int, str, str]:
    stdout = StringIO()
    stderr = StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = windows_check.main(args)
    return code, stdout.getvalue(), stderr.getvalue()


def line_pattern(status: str, name: str, passed: int, failed: int, skipped: int) -> str:
    return (
        rf"(?m)^{status} {re.escape(name)} passed={passed} failed={failed} "
        rf"skipped={skipped} \(\d+\.\ds\)$"
    )


class WindowsCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="windows-check-")
        self.repo = Path(self._tmp.name)
        package(self.repo, "blood-mkclean")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_passing_summary(self) -> None:
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            f"sys.stderr.write({PASS_SUMMARY!r})\n"
            "raise SystemExit(0)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood)]
        )
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, line_pattern("PASS", "blood-mkclean", 4, 0, 1))
        self.assertIn("WINDOWS_CHECK: PASS\n", out)
        self.assertNotIn("WINDOWS_CHECK: FAIL", out)
        self.assertNotIn("unit-tests", out)

    def test_failing_summary(self) -> None:
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            f"sys.stderr.write({FAIL_SUMMARY!r})\n"
            "raise SystemExit(1)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood)]
        )
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, line_pattern("FAIL", "blood-mkclean", 1, 2, 3))
        self.assertIn("WINDOWS_CHECK: FAIL\n", out)

    def test_nonzero_exit_with_zero_failures(self) -> None:
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            "sys.stderr.write('passed=4 failed=0 skipped=0\\n')\n"
            "raise SystemExit(2)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood)]
        )
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, line_pattern("FAIL", "blood-mkclean", 4, 0, 0))
        self.assertIn("WINDOWS_CHECK: FAIL\n", out)

    def test_missing_binary_and_missing_package(self) -> None:
        missing = self.repo / "missing-blood"
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(missing)]
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn("blood", err.lower())
        self.assertNotIn("WINDOWS_CHECK: PASS", out)

        blood = write_fake_blood(
            self.repo,
            "import sys\nprint('blood 0.0.27')\nraise SystemExit(0)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood), "--pkg", "no-such-pkg"]
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn("no-such-pkg", err)

    def test_discovery_uses_blood_bin_env(self) -> None:
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            "sys.stderr.write('passed=1 failed=0 skipped=0\\n')\n"
            "raise SystemExit(0)\n",
        )
        with patch.dict(os.environ, {"BLOOD_BIN": str(blood)}):
            code, out, err = invoke(["--repo", str(self.repo)])
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, line_pattern("PASS", "blood-mkclean", 1, 0, 0))

    def test_all_pkgs_json_and_default_scope(self) -> None:
        package(self.repo, "blood-corec", "package.blood")
        package(self.repo, "blood-skip")
        (self.repo / "blood-skip" / "Blood.toml").unlink()
        package(self.repo, "blood", "package.blood")
        (self.repo / "notes").mkdir()
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "from pathlib import Path\n"
            "log = Path(__file__).resolve().with_name('calls.txt')\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27 (#fixture)')\n"
            "    raise SystemExit(0)\n"
            "name = Path.cwd().name\n"
            "with log.open('a', encoding='utf-8') as handle:\n"
            "    handle.write(name + '\\n')\n"
            "if name == 'blood-corec':\n"
            "    sys.stderr.write('passed=2 failed=1 skipped=0\\n')\n"
            "    raise SystemExit(1)\n"
            "sys.stderr.write('passed=3 failed=0 skipped=0\\n')\n"
            "raise SystemExit(0)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood)]
        )
        self.assertEqual(code, 0, out + err)
        calls = (self.repo / "calls.txt").read_text(encoding="utf-8").split()
        self.assertEqual(calls, ["blood-mkclean"])

        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood), "--all-pkgs", "--json"]
        )
        self.assertEqual(code, 1, out + err)
        calls = (self.repo / "calls.txt").read_text(encoding="utf-8").split()
        self.assertEqual(calls, ["blood-mkclean", "blood", "blood-corec", "blood-mkclean"])
        self.assertRegex(out, line_pattern("PASS", "blood", 3, 0, 0))
        self.assertRegex(out, line_pattern("FAIL", "blood-corec", 2, 1, 0))
        self.assertRegex(out, line_pattern("PASS", "blood-mkclean", 3, 0, 0))
        self.assertNotIn("blood-skip", out)
        self.assertIn("WINDOWS_CHECK: FAIL\n", out)
        payload = json.loads(out[out.rfind("\n{") + 1 :])
        self.assertEqual(payload["overall"], "FAIL")
        self.assertEqual(payload["blood_version"], "blood 0.0.27 (#fixture)")
        self.assertEqual(payload["host_os"], platform.system())
        self.assertIsNone(payload["unit"])
        names = [item["name"] for item in payload["packages"]]
        self.assertEqual(names, ["blood", "blood-corec", "blood-mkclean"])
        by_name = {item["name"]: item for item in payload["packages"]}
        self.assertEqual(by_name["blood-corec"]["status"], "FAIL")
        self.assertEqual(by_name["blood-corec"]["failed"], 1)
        self.assertEqual(by_name["blood-corec"]["exit_code"], 1)
        self.assertEqual(by_name["blood-mkclean"]["passed"], 3)
        self.assertIn("duration_s", by_name["blood"] )

    def test_unit_pass_and_fail(self) -> None:
        unit = self.repo / "tests" / "unit"
        unit.mkdir(parents=True)
        (unit / "test_ok.py").write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_ok(self):\n"
            "        self.assertTrue(True)\n",
            encoding="utf-8",
        )
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            "sys.stderr.write('passed=1 failed=0 skipped=0\\n')\n"
            "raise SystemExit(0)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood), "--unit", "--json"]
        )
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, line_pattern("PASS", "unit-tests", 1, 0, 0))
        self.assertIn("WINDOWS_CHECK: PASS\n", out)
        payload = json.loads(out[out.rfind("\n{") + 1 :])
        self.assertEqual(payload["overall"], "PASS")
        self.assertEqual(payload["unit"]["status"], "PASS")
        self.assertEqual(payload["unit"]["passed"], 1)
        self.assertEqual(payload["unit"]["failed"], 0)

        (unit / "test_ok.py").write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_bad(self):\n"
            "        self.assertTrue(False)\n",
            encoding="utf-8",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood), "--unit"]
        )
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, line_pattern("FAIL", "unit-tests", 0, 1, 0))
        self.assertIn("WINDOWS_CHECK: FAIL\n", out)

    def test_issue103_json_failed_and_skipped_choices(self) -> None:
        report = {
            "passed": 1,
            "failed": 1,
            "skipped": 1,
            "choices": [
                {"name": "pkg.passes", "observation": {"stop": "Complete"}},
                {"name": "pkg.fails", "observation": {"stop": "Failed"}},
                {"name": "pkg.skips", "observation": {"stop": "Skipped"}},
            ],
        }
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            f"sys.stdout.write({json.dumps(report)!r})\n"
            "raise SystemExit(1)\n",
        )
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.repo), "config", "user.email", "windows-check@example.com"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(self.repo), "config", "user.name", "windows-check"],
            check=True,
        )
        (self.repo / "README").write_text("fixture\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "README"], check=True)
        subprocess.run(
            ["git", "-C", str(self.repo), "commit", "-q", "-m", "init"],
            check=True,
        )
        sha = subprocess.check_output(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"],
            text=True,
        ).strip()
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood), "--json"]
        )
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, line_pattern("FAIL", "blood-mkclean", 1, 1, 1))
        self.assertIn("  FAILED blood-mkclean: pkg.fails\n", out)
        self.assertIn("  SKIPPED blood-mkclean: pkg.skips\n", out)
        self.assertNotIn("pkg.passes", out)
        payload = json.loads(out[out.rfind("\n{") + 1 :])
        item = payload["packages"][0]
        self.assertEqual(item["failed_tests"], ["pkg.fails"])
        self.assertEqual(item["skipped_tests"], ["pkg.skips"])
        self.assertEqual(payload["failed_tests"], ["blood-mkclean: pkg.fails"])
        self.assertEqual(payload["commit"], sha)
        self.assertIsNone(payload["unit"])

    def test_issue103_text_fallback_fail_header(self) -> None:
        header = "corec.array.size_align matches array.c SizeAlign (depth 0, Direct) native"
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            "sys.stderr.write(\n"
            f"    {header!r} + '\\n'\n"
            "    '  fail cases=1: blood failure: assert failed in corec\\n'\n"
            "    'passed=3 failed=1 skipped=2\\n'\n"
            ")\n"
            "raise SystemExit(1)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood), "--json"]
        )
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, line_pattern("FAIL", "blood-mkclean", 3, 1, 2))
        self.assertIn(f"  FAILED blood-mkclean: {header}\n", out)
        payload = json.loads(out[out.rfind("\n{") + 1 :])
        item = payload["packages"][0]
        self.assertEqual(item["failed_tests"], [header])
        self.assertEqual(item["skipped_tests"], [])
        self.assertEqual(payload["failed_tests"], [f"blood-mkclean: {header}"])
        self.assertEqual(payload["commit"], "")

    def test_issue103_unit_failure_names(self) -> None:
        unit = self.repo / "tests" / "unit"
        unit.mkdir(parents=True)
        (unit / "test_names.py").write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_bad(self):\n"
            "        self.assertTrue(False)\n"
            "    def test_boom(self):\n"
            "        raise RuntimeError('boom')\n"
            "    def test_later(self):\n"
            "        self.skipTest('later')\n"
            "    def test_ok(self):\n"
            "        self.assertTrue(True)\n",
            encoding="utf-8",
        )
        blood = write_fake_blood(
            self.repo,
            "import sys\n"
            "if '--version' in sys.argv:\n"
            "    print('blood 0.0.27')\n"
            "    raise SystemExit(0)\n"
            "sys.stderr.write('passed=1 failed=0 skipped=0\\n')\n"
            "raise SystemExit(0)\n",
        )
        code, out, err = invoke(
            ["--repo", str(self.repo), "--blood-bin", str(blood), "--unit", "--json"]
        )
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, line_pattern("FAIL", "unit-tests", 1, 2, 1))
        self.assertIn("  FAILED unit-tests: test_bad (test_names.T.test_bad)\n", out)
        self.assertIn("  FAILED unit-tests: test_boom (test_names.T.test_boom)\n", out)
        self.assertIn("  SKIPPED unit-tests: test_later (test_names.T.test_later)\n", out)
        payload = json.loads(out[out.rfind("\n{") + 1 :])
        self.assertEqual(
            payload["unit"]["failed_tests"],
            [
                "test_boom (test_names.T.test_boom)",
                "test_bad (test_names.T.test_bad)",
            ],
        )
        self.assertEqual(
            payload["unit"]["skipped_tests"],
            ["test_later (test_names.T.test_later)"],
        )
        self.assertEqual(
            payload["failed_tests"],
            [
                "unit-tests: test_boom (test_names.T.test_boom)",
                "unit-tests: test_bad (test_names.T.test_bad)",
            ],
        )

    def test_issue103_unit_blood_on_path(self) -> None:
        bindir = self.repo / "blood-bin"
        bindir.mkdir()
        blood = bindir / "blood"
        blood.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then echo blood 0.0.27; exit 0; fi\n"
            "if [ \"$1\" = \"--from-unit\" ]; then echo from-unit; exit 0; fi\n"
            "echo passed=1 failed=0 skipped=0 >&2\n"
            "exit 0\n",
            encoding="utf-8",
        )
        blood.chmod(0o755)
        unit = self.repo / "tests" / "unit"
        unit.mkdir(parents=True)
        (unit / "test_calls_blood.py").write_text(
            "import subprocess\n"
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_calls(self):\n"
            "        proc = subprocess.run(\n"
            "            ['blood', '--from-unit'], capture_output=True, text=True\n"
            "        )\n"
            "        self.assertEqual(proc.returncode, 0, proc.stderr)\n"
            "        self.assertIn('from-unit', proc.stdout)\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            code, out, err = invoke(
                ["--repo", str(self.repo), "--blood-bin", str(blood), "--unit"]
            )
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, line_pattern("PASS", "unit-tests", 1, 0, 0))

    def test_issue103_ps1_pkg_parameter(self) -> None:
        text = (REPO / "scripts" / "windows_check.ps1").read_text(encoding="utf-8")
        self.assertRegex(text, r"\[string\[\]\]\$Pkg\s*=\s*@\(\)")
        self.assertNotIn("&&", text)
        self.assertIn('--pkg', text)
        self.assertIn("$Pkg", text)

    def test_issue103_ps1_does_not_capture_invoke_output(self) -> None:
        text = (REPO / "scripts" / "windows_check.ps1").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"=\s*Invoke-WindowsCheck\b")
        self.assertRegex(text, r"(?m)^[ \t]*Invoke-WindowsCheck\b")
        self.assertIn("$script:CheckCode", text)
        self.assertRegex(text, r"\[string\[\]\]\$Pkg\s*=\s*@\(\)")
        self.assertNotIn("&&", text)
        self.assertIn("--pkg", text)
        self.assertIn("finally", text)
        self.assertIn("origin/main", text)

    def test_script_files(self) -> None:
        script = REPO / "scripts" / "windows_check.py"
        wrapper = REPO / "scripts" / "windows_check.ps1"
        skill = REPO / ".grok" / "skills" / "blood-verify" / "SKILL.md"
        self.assertTrue(script.is_file(), script)
        self.assertTrue(script.stat().st_mode & stat.S_IXUSR)
        text = wrapper.read_text(encoding="utf-8")
        self.assertNotIn("&&", text)
        self.assertIn("BLOOD_BIN", text)
        self.assertIn("LOCALAPPDATA", text)
        self.assertIn("Get-Command", text)
        self.assertIn("finally", text)
        self.assertIn("origin/main", text)
        self.assertIn("windows_check.py", text)
        skill_text = skill.read_text(encoding="utf-8")
        self.assertIn("scripts/windows_check.py", skill_text)
        self.assertIn("scripts/windows_check.ps1", skill_text)


if __name__ == "__main__":
    unittest.main()
