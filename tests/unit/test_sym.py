#!/usr/bin/env python3
"""Tests for scripts/sym.py, the Blood and C symbol locator."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
SYM = REPO / "scripts" / "sym.py"

# Line numbers are 1-based and match FIXTURE_LINES.
FIXTURE_LINES = [
    "/// demo fixture",
    "namespace demo",
    "",
    'const GREETING: str = "brace } and fn ghost() { skip }"',
    "",
    "// fn commented_out() {",
    "/* fn blocked_out() { }",
    "*/",
    "",
    "fn nested_owner(v: i32) -> i32 {",
    '    let s = "{ not } a fn fake() { }"',
    "    let ch = '}'",
    "    if v > 0 {",
    "        if v > 1 {",
    "            v",
    "        } else {",
    "            1",
    "        }",
    "    } else {",
    "        0",
    "    }",
    "}",
    "",
    "fn multi_line(",
    "    left: i32,",
    "    right: i32,",
    ") -> i32 needs { std.sys.Stdio } fails { std.sys.IoError } {",
    "    if left > right {",
    "        left",
    "    } else {",
    "        right",
    "    }",
    "}",
    "",
    'test "dup name" {',
    '    let x = "{}"',
    "}",
    "",
    'test "dup name" {',
    "    let y = nested_owner(1)",
    "}",
    "",
    "pub struct Pair {",
    "    a: i32,",
    "    b: i32,",
    "}",
    "",
    "pub enum Kind {",
    "    A,",
    "    B,",
    "}",
    "",
    "pub type Alias = i32",
    "",
    "trait Draw {",
    "}",
    "",
    "impl Draw for Pair {",
    "}",
    "",
    "effect Store {",
    "}",
    "",
    "handler Store {",
    "}",
]
FIXTURE = "\n".join(FIXTURE_LINES) + "\n"

EXPECTED_SPANS = [
    (4, 4, "const", "GREETING"),
    (10, 22, "fn", "nested_owner"),
    (24, 33, "fn", "multi_line"),
    (35, 37, "test", "dup name"),
    (39, 41, "test", "dup name"),
    (43, 46, "struct", "Pair"),
    (48, 51, "enum", "Kind"),
    (53, 53, "type", "Alias"),
    (55, 56, "trait", "Draw"),
    (58, 59, "impl", "Draw for Pair"),
    (61, 62, "effect", "Store"),
    (64, 65, "handler", "Store"),
]

C_FIXTURE = textwrap.dedent(
    """\
    /* fn hidden(void) { } */
    #define ADD(a, b) ((a) + (b))
    typedef struct {
        int n;
    } Box;

    struct Point {
        int x;
        int y;
    };

    static int
    WriteChunkCount(int n)
    {
        if (n > 0) {
            return ADD(n, 1);
        }
        return 0;
    }
    """
)

BLOOD_PAIR = textwrap.dedent(
    """\
    fn write_chunk_count(n: i32) -> i32 {
        n
    }
    """
)

FN_START_RE = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?fn\s+[A-Za-z_]"
)


class SymTests(unittest.TestCase):
    def run_sym(self, args, cwd=None, env=None, root=None):
        cmd = [sys.executable, str(SYM), *args]
        if root is not None:
            cmd[2:2] = ["--root", str(root)]
        return subprocess.run(
            cmd,
            cwd=str(cwd or REPO),
            env=env,
            capture_output=True,
            text=True,
        )

    def parse_list(self, stdout: str):
        rows = []
        for line in stdout.splitlines():
            if not line.strip():
                continue
            match = re.match(
                r"^(?P<path>.+):(?P<start>\d+)-(?P<end>\d+) (?P<kind>\S+) (?P<name>.*)$",
                line,
            )
            self.assertIsNotNone(match, line)
            rows.append(
                (
                    match.group("path"),
                    int(match.group("start")),
                    int(match.group("end")),
                    match.group("kind"),
                    match.group("name"),
                )
            )
        return rows

    def test_executable_bit(self):
        self.assertTrue(SYM.is_file(), "scripts/sym.py is missing")
        mode = SYM.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, "scripts/sym.py is not user-executable")
        self.assertTrue(os.access(SYM, os.X_OK))

    def test_fixture_spans_skip_strings_comments_and_duplicate_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "workspace.blood").write_text("workspace\n", encoding="utf-8")
            src = root / "demo.blood"
            src.write_text(FIXTURE, encoding="utf-8")
            proc = self.run_sym(["list", "demo.blood"], cwd=root, root=root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = self.parse_list(proc.stdout)
        spans = [(start, end, kind, name) for _path, start, end, kind, name in rows]
        self.assertEqual(spans, EXPECTED_SPANS)
        names = [name for _s, _e, _k, name in spans]
        self.assertNotIn("commented_out", names)
        self.assertNotIn("blocked_out", names)
        self.assertNotIn("ghost", names)
        self.assertNotIn("fake", names)
        self.assertEqual(names.count("dup name"), 2)

    def test_fixture_at_inside_multiline_and_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "workspace.blood").write_text("workspace\n", encoding="utf-8")
            (root / "demo.blood").write_text(FIXTURE, encoding="utf-8")
            inside = self.run_sym(["at", "demo.blood", "31"], cwd=root, root=root)
            signature = self.run_sym(["at", "demo.blood", "27"], cwd=root, root=root)
            nested = self.run_sym(["at", "demo.blood", "16"], cwd=root, root=root)
            blank = self.run_sym(["at", "demo.blood", "3"], cwd=root, root=root)
        self.assertEqual(inside.returncode, 0, inside.stderr)
        self.assertIn("demo.blood:24-33 fn multi_line", inside.stdout)
        self.assertEqual(signature.returncode, 0, signature.stderr)
        self.assertIn("demo.blood:24-33 fn multi_line", signature.stdout)
        self.assertEqual(nested.returncode, 0, nested.stderr)
        self.assertIn("demo.blood:10-22 fn nested_owner", nested.stdout)
        self.assertEqual(blank.returncode, 1, blank.stdout)
        self.assertNotIn("Traceback", blank.stderr)

    def test_pipeline_function_starts_match_regex(self):
        path = REPO / "blood-mkclean" / "pipeline.blood"
        text = path.read_text(encoding="utf-8")
        regex_starts = [
            i
            for i, line in enumerate(text.splitlines(), 1)
            if FN_START_RE.match(line)
        ]
        self.assertGreaterEqual(len(regex_starts), 289)
        proc = self.run_sym(
            ["list", "blood-mkclean/pipeline.blood", "--kind", "fn"],
            cwd=REPO,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = self.parse_list(proc.stdout)
        self.assertTrue(all(kind == "fn" for _p, _s, _e, kind, _n in rows))
        starts = [start for _p, start, _e, _k, _n in rows]
        self.assertEqual(starts, regex_starts)
        self.assertTrue(rows[0][0].endswith("blood-mkclean/pipeline.blood"))
        digit = next(row for row in rows if row[4] == "digit")
        lines = text.splitlines()
        self.assertTrue(lines[digit[1] - 1].startswith("fn digit("))
        self.assertEqual(lines[digit[2] - 1].strip(), "}")

    def test_commands_from_root_and_package_dir(self):
        cases = [
            (REPO, "blood-mkclean/pipeline.blood"),
            (REPO / "blood-mkclean", "pipeline.blood"),
        ]
        for cwd, file_arg in cases:
            listed = self.run_sym(
                ["list", file_arg, "--kind", "fn", "--filter", "digit"],
                cwd=cwd,
            )
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertIn(
                "blood-mkclean/pipeline.blood:46-",
                listed.stdout.splitlines()[0],
            )
            shown = self.run_sym(
                ["show", "digit", "--file", file_arg, "--max-lines", "20"],
                cwd=cwd,
            )
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertIn("== blood-mkclean/pipeline.blood:46-", shown.stdout)
            self.assertIn("fn digit", shown.stdout)
            self.assertRegex(shown.stdout, r"(?m)^46: ")
            at = self.run_sym(["at", file_arg, "48"], cwd=cwd)
            self.assertEqual(at.returncode, 0, at.stderr)
            self.assertIn("blood-mkclean/pipeline.blood:46-", at.stdout)
            self.assertIn(" fn digit", at.stdout)
            callers = self.run_sym(
                ["callers", "digit", "--path", file_arg],
                cwd=cwd,
            )
            self.assertEqual(callers.returncode, 0, callers.stderr)
            self.assertRegex(
                callers.stdout,
                r"blood-mkclean/pipeline\.blood:46: \[def\].*fn digit\(",
            )
            self.assertRegex(
                callers.stdout,
                r"blood-mkclean/pipeline\.blood:\d+: (?!\[def\]).*digit\(",
            )
            sliced = self.run_sym(["slice", file_arg, "46", "48"], cwd=cwd)
            self.assertEqual(sliced.returncode, 0, sliced.stderr)
            self.assertRegex(
                sliced.stdout,
                r"== blood-mkclean/pipeline\.blood 46-48 of \d+ ==",
            )
            self.assertRegex(sliced.stdout, r"(?m)^46: fn digit\(")
            self.assertRegex(sliced.stdout, r"(?m)^48: ")

    def test_show_cap_remainder_pair_and_missing(self):
        listed = self.run_sym(
            ["list", "blood-mkclean/pipeline.blood", "--kind", "fn", "--filter", "clean_one_track"],
            cwd=REPO,
        )
        self.assertEqual(listed.returncode, 0, listed.stderr)
        rows = [row for row in self.parse_list(listed.stdout) if row[4] == "clean_one_track"]
        self.assertEqual(len(rows), 1)
        _path, start, end, _kind, _name = rows[0]
        self.assertGreater(end - start + 1, 250)
        shown = self.run_sym(
            ["show", "clean_one_track", "--file", "blood-mkclean/pipeline.blood"],
            cwd=REPO,
        )
        self.assertEqual(shown.returncode, 0, shown.stderr)
        body = [line for line in shown.stdout.splitlines() if re.match(r"^\d+:", line)]
        self.assertEqual(len(body), 250)
        footer = re.search(
            r"scripts/sym\.py slice (\S+) (\d+) (\d+)",
            shown.stdout,
        )
        self.assertIsNotNone(footer, shown.stdout)
        self.assertTrue(footer.group(1).endswith("blood-mkclean/pipeline.blood"))
        self.assertEqual(int(footer.group(2)), start + 250)
        self.assertEqual(int(footer.group(3)), end)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "workspace.blood").write_text("workspace\n", encoding="utf-8")
            (root / "pair.blood").write_text(BLOOD_PAIR, encoding="utf-8")
            (root / "pair.c").write_text(C_FIXTURE, encoding="utf-8")
            paired = self.run_sym(
                ["show", "write_chunk_count", "--pair"],
                cwd=root,
                root=root,
            )
        self.assertEqual(paired.returncode, 0, paired.stderr)
        self.assertIn("fn write_chunk_count", paired.stdout)
        self.assertIn("fn WriteChunkCount", paired.stdout)
        self.assertRegex(paired.stdout, r"== .*pair\.blood:\d+-\d+ fn write_chunk_count ==")
        self.assertRegex(paired.stdout, r"== .*pair\.c:\d+-\d+ fn WriteChunkCount ==")

        missing = self.run_sym(["show", "definitely_missing_symbol_zz"], cwd=REPO)
        self.assertEqual(missing.returncode, 1)
        self.assertNotIn("Traceback", missing.stderr)

    def test_slice_errors_and_callers_missing(self):
        missing = self.run_sym(
            ["slice", "blood-mkclean/no-such-file.blood", "1", "2"],
            cwd=REPO,
        )
        self.assertEqual(missing.returncode, 2)
        self.assertNotIn("Traceback", missing.stderr)
        bad = self.run_sym(["slice", "blood-mkclean/pipeline.blood", "4"], cwd=REPO)
        self.assertEqual(bad.returncode, 2)
        none = self.run_sym(
            ["callers", "definitely_missing_symbol_zz", "--path", "blood-mkclean/pipeline.blood"],
            cwd=REPO,
        )
        self.assertEqual(none.returncode, 1)

    def test_skips_vendored_and_build_unless_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "workspace.blood").write_text("workspace\n", encoding="utf-8")
            tremor = root / "libmatroska2" / "tremor"
            tremor.mkdir(parents=True)
            (tremor / "hidden.c").write_text(
                "int tremor_only(void) { return 1; }\n",
                encoding="utf-8",
            )
            build = root / "build-dev"
            build.mkdir()
            (build / "gen.c").write_text(
                "int build_only(void) { return 2; }\n",
                encoding="utf-8",
            )
            bzip = root / "libmatroska2" / "bzip2"
            bzip.mkdir(parents=True)
            (bzip / "block.c").write_text(
                "int bzip_only(void) { return 3; }\n",
                encoding="utf-8",
            )
            (root / "keep.blood").write_text(
                "fn kept() {\n    1\n}\n",
                encoding="utf-8",
            )
            hidden = self.run_sym(["show", "tremor_only"], cwd=root, root=root)
            built = self.run_sym(["show", "build_only"], cwd=root, root=root)
            packed = self.run_sym(["show", "bzip_only"], cwd=root, root=root)
            kept = self.run_sym(["show", "kept"], cwd=root, root=root)
            explicit = self.run_sym(
                ["show", "tremor_only", "--file", "libmatroska2/tremor/hidden.c"],
                cwd=root,
                root=root,
            )
        self.assertEqual(hidden.returncode, 1, hidden.stdout)
        self.assertEqual(built.returncode, 1, built.stdout)
        self.assertEqual(packed.returncode, 1, packed.stdout)
        self.assertEqual(kept.returncode, 0, kept.stderr)
        self.assertEqual(explicit.returncode, 0, explicit.stderr)
        self.assertIn("tremor_only", explicit.stdout)

    def test_c_list_macros_structs_and_typedefs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            (root / "pair.c").write_text(C_FIXTURE, encoding="utf-8")
            proc = self.run_sym(["list", "pair.c"], cwd=root, root=root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = self.parse_list(proc.stdout)
        by_name = {name: (start, end, kind) for _p, start, end, kind, name in rows}
        self.assertEqual(by_name["ADD"][2], "macro")
        self.assertEqual(by_name["Box"][2], "typedef")
        self.assertEqual(by_name["Point"][2], "struct")
        self.assertEqual(by_name["WriteChunkCount"][2], "fn")
        self.assertGreater(by_name["WriteChunkCount"][1], by_name["WriteChunkCount"][0])

    def test_api_fake_blood_and_missing_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            bindir = home / ".blood" / "bin"
            bindir.mkdir(parents=True)
            fake = bindir / "blood"
            fake.write_text(
                textwrap.dedent(
                    """\
                    #!/usr/bin/env python3
                    import sys
                    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
                    if cmd == "map":
                        print("std.vec.Vec.push")
                        print("std.vec.Vec.pop")
                        print("std.sys.Fs.read")
                        sys.exit(0)
                    if cmd == "show" and len(sys.argv) > 2:
                        print("pub fn " + sys.argv[2] + "(value: u8)")
                        sys.exit(0)
                    sys.stderr.write("unknown\\n")
                    sys.exit(2)
                    """
                ),
                encoding="utf-8",
            )
            fake.chmod(0o755)
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["PATH"] = "/usr/bin:/bin"
            found = self.run_sym(["api", "Vec"], cwd=REPO, env=env)
            empty = self.run_sym(["api", "no_such_symbol"], cwd=REPO, env=env)
            env_missing = os.environ.copy()
            env_missing["HOME"] = str(Path(tmp) / "empty-home")
            env_missing["PATH"] = "/usr/bin:/bin"
            (Path(tmp) / "empty-home").mkdir()
            missing = self.run_sym(["api", "Vec"], cwd=REPO, env=env_missing)
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertIn("pub fn std.vec.Vec.push(value: u8)", found.stdout)
        self.assertIn("pub fn std.vec.Vec.pop(value: u8)", found.stdout)
        self.assertNotIn("Fs.read", found.stdout)
        self.assertEqual(empty.returncode, 1, empty.stdout)
        self.assertEqual(missing.returncode, 2, missing.stdout + missing.stderr)
        self.assertIn("blood", missing.stderr.lower())
        self.assertNotIn("Traceback", missing.stderr)

    def test_map_file_pairs_c_to_blood(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "workspace.blood").write_text("workspace\n", encoding="utf-8")
            (root / "clean.blood").write_text(
                "fn clean_tracks() {\n    1\n}\n",
                encoding="utf-8",
            )
            (root / "clean.c").write_text(
                "void CleanTracks(void) {\n    return;\n}\n",
                encoding="utf-8",
            )
            (root / "map.txt").write_text(
                "CleanTracks clean_tracks\n",
                encoding="utf-8",
            )
            proc = self.run_sym(
                ["show", "clean_tracks", "--pair", "--map", "map.txt"],
                cwd=root,
                root=root,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("fn clean_tracks", proc.stdout)
        self.assertIn("fn CleanTracks", proc.stdout)


if __name__ == "__main__":
    unittest.main()
