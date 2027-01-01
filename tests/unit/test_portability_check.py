#!/usr/bin/env python3
"""Windows portability pre-check (#72 failing patterns, #90 allowances)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import portability_check as pc  # noqa: E402

SCRIPT = REPO / "scripts" / "portability_check.py"


def run_cli(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd or REPO),
        text=True,
        capture_output=True,
        check=False,
    )


class PatternTests(unittest.TestCase):
    def test_tmp_ln_delimiter_and_unguarded_symlink_fail(self) -> None:
        blood = "\n".join(
            [
                'test "tmp" {',
                '    let p = "/tmp/a.mkv"',
                "}",
                'test "tmp single" {',
                "    let q = '/tmp/b.mkv'",
                "}",
                'test "link shell" {',
                '    run("ln -s src dst")',
                "}",
                'test "chmod" {',
                '    run("chmod 644 out.mkv")',
                "}",
                'test "delim" {',
                '    assert dst == "dir/clean.file.mkv"',
                "}",
                'test "sep" {',
                '    assert sep == "/"',
                "}",
                'test "raw symlink" {',
                "    std.sys.Fs.symlink(target, link)?",
                "}",
                "",
            ]
        )
        findings = pc.scan_text("sample.blood", blood)
        rules = {item.rule for item in findings}
        self.assertIn("tmp-path", rules)
        self.assertIn("posix-shell", rules)
        self.assertIn("host-delimiter", rules)
        self.assertIn("symlink-skip", rules)
        formatted = [item.format() for item in findings]
        self.assertTrue(any(line.startswith("sample.blood:") and ": tmp-path:" in line for line in formatted))
        self.assertTrue(any(": posix-shell:" in line for line in formatted))
        self.assertTrue(any(": host-delimiter:" in line for line in formatted))
        self.assertTrue(any(": symlink-skip:" in line for line in formatted))

    def test_python_tmp_and_ln_fail_but_chmod_is_allowed(self) -> None:
        tmp = pc.scan_text("scripts/example.py", 'out = "/tmp/mkclean-out"\n')
        self.assertEqual([item.rule for item in tmp], ["tmp-path"])
        ln = pc.scan_text("scripts/example.py", 'os.system("ln -s a b")\n')
        self.assertTrue(any(item.rule == "posix-shell" for item in ln))
        chmod = pc.scan_text("scripts/mkclean_side_by_side.py", "os.chmod(dest, 0o644)\n")
        self.assertEqual(chmod, [])

    def test_issue_90_patterns_pass(self) -> None:
        blood = "\n".join(
            [
                "provide { std.sys.SystemFs, std.sys.SystemEnv, std.sys.Stdio.Capture } {",
                "    let tmp = std.test.TempDir.new()?",
                "    defer std.test.TempDir.close_quiet(move tmp)",
                '    let p = std.test.TempDir.join(tmp, "a.mkv")?',
                "    assert p.len() > 0",
                "}",
                'assert default_dst("dir/file.mkv") == expect_host_dst("dir", "clean.file.mkv")',
                'assert default_dst("file.mkv") == expect_host_dst("", "clean.file.mkv")',
                'assert corec.path.add_path_delimiter_for_os(dir) == expected',
                'test "guarded" {',
                "    if !symlink_or_skip(corpus.clone(), link)? {",
                "        return",
                "    }",
                "}",
                "",
            ]
        )
        self.assertEqual(pc.scan_text("good.blood", blood), [])

    def test_inline_opt_out_is_line_local(self) -> None:
        blood = "\n".join(
            [
                "// portability-ok:",
                'let leaked = "/tmp/still-bad.mkv"',
                'let allowed = "/tmp/fixture.mkv" // portability-ok: string fixture',
                "",
            ]
        )
        findings = pc.scan_text("opt.blood", blood)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].line, 2)
        self.assertEqual(findings[0].rule, "tmp-path")

    def test_self_literals_are_excluded(self) -> None:
        checker = pc.scan_file(SCRIPT)
        own = pc.scan_file(Path(__file__))
        self.assertEqual(checker, [])
        self.assertEqual(own, [])


class CliTests(unittest.TestCase):
    def test_executable_bit(self) -> None:
        mode = SCRIPT.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR)

    def test_paths_json_and_usage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.blood"
            path.write_text('let p = "/tmp/a.mkv"\n', encoding="utf-8")
            human = run_cli(["--paths", str(path)])
            self.assertEqual(human.returncode, 1, human.stderr)
            self.assertIn("tmp-path:", human.stdout)
            parsed = run_cli(["--paths", str(path), "--json"])
            self.assertEqual(parsed.returncode, 1, parsed.stderr)
            payload = json.loads(parsed.stdout)
            self.assertGreaterEqual(payload["count"], 1)
            self.assertEqual(payload["findings"][0]["rule"], "tmp-path")
            self.assertIn("message", payload["findings"][0])
        usage = run_cli(["--not-a-flag"])
        self.assertEqual(usage.returncode, 2)

    def test_untracked_fallback_and_repo_all_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
            (root / "ok.blood").write_text('test "ok" { let n = 1 }\n', encoding="utf-8")
            subprocess.run(["git", "add", "ok.blood"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)
            (root / "new.blood").write_text('let p = "/tmp/new.mkv"\n', encoding="utf-8")
            proc = run_cli(["--root", str(root)])
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("tmp-path:", proc.stdout)
        clean = run_cli(["--all"])
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)


if __name__ == "__main__":
    unittest.main()
