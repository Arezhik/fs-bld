#!/usr/bin/env python3
"""CLI tests for scripts/blood_tdd.py."""
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TDD = ROOT / "scripts" / "blood_tdd.py"
BLOOD = Path.home() / ".blood" / "bin" / "blood"


def run_tdd(args, stdin=None):
    return subprocess.run(
        [sys.executable, str(TDD), *args],
        input=stdin,
        text=True,
        capture_output=True,
        check=False,
    )


def blood_check(source: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory(prefix="blood-tdd-syntax-") as tmp:
        root = Path(tmp)
        (root / "package.blood").write_text(
            'Package {\n    name: "scaffold",\n}\n', encoding="utf-8"
        )
        (root / "src").mkdir()
        (root / "src" / "main.blood").write_text(source, encoding="utf-8")
        return subprocess.run(
            [str(BLOOD), "check"],
            cwd=root,
            text=True,
            capture_output=True,
            check=False,
        )


class BloodTddTests(unittest.TestCase):
    def test_executable_bit(self):
        mode = TDD.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR)

    def test_scaffold_c_probe_and_parity_vectors(self):
        c_vectors = [
            {
                "fn": "StringToInt",
                "args": ["0x10", -1],
                "result": 16,
                "status": "ok",
            }
        ]
        parity = {
            "input_hex": "1a45dfa3",
            "flags": "--regression",
            "c_rc": 0,
            "c_out_hex": "1a45dfa3",
        }
        with tempfile.TemporaryDirectory(prefix="blood-tdd-vec-") as tmp:
            c_path = Path(tmp) / "c.json"
            p_path = Path(tmp) / "p.json"
            out_path = Path(tmp) / "out.blood"
            c_path.write_text(json.dumps(c_vectors), encoding="utf-8")
            p_path.write_text(json.dumps(parity), encoding="utf-8")
            c_proc = run_tdd(
                ["scaffold", "--vectors", str(c_path), "--name", "stringtoint", "--out", str(out_path)]
            )
            self.assertEqual(c_proc.returncode, 0, c_proc.stderr)
            generated = out_path.read_text(encoding="utf-8")
            self.assertIn(generated.strip(), c_proc.stdout)
            self.assertIn('test "test_stringtoint_0"', generated)
            self.assertIn("StringToInt", generated)
            self.assertIn("0x10", generated)
            self.assertIn("16", generated)
            self.assertNotIn("needs", generated)
            self.assertNotIn("#[", generated)
            if BLOOD.is_file():
                checked = blood_check(generated)
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

            p_proc = run_tdd(["scaffold", "--vectors", str(p_path), "--name", "parity"])
            self.assertEqual(p_proc.returncode, 0, p_proc.stderr)
            parity_src = p_proc.stdout
            self.assertIn('test "test_parity_0"', parity_src)
            self.assertIn("1a45dfa3", parity_src)
            self.assertIn("--regression", parity_src)
            self.assertIn("c_rc", parity_src)
            self.assertNotIn("needs", parity_src)
            self.assertNotIn("#[", parity_src)
            if BLOOD.is_file():
                checked = blood_check(parity_src)
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_record_red_green_and_status(self):
        with tempfile.TemporaryDirectory(prefix="blood-tdd-log-") as tmp:
            log_path = Path(tmp) / "tdd.jsonl"
            red = run_tdd(
                [
                    "record",
                    "--phase",
                    "red",
                    "--test",
                    "string_to_int",
                    "--log",
                    str(log_path),
                    "--",
                    sys.executable,
                    "-c",
                    "import sys; sys.exit(3)",
                ]
            )
            self.assertEqual(red.returncode, 0, red.stderr)
            self.assertIn("TDD_RED: FAIL (expected)", red.stdout)
            green = run_tdd(
                [
                    "record",
                    "--phase",
                    "green",
                    "--test",
                    "string_to_int",
                    "--log",
                    str(log_path),
                    "--",
                    sys.executable,
                    "-c",
                    "import sys; sys.exit(0)",
                ]
            )
            self.assertEqual(green.returncode, 0, green.stderr)
            self.assertIn("TDD_GREEN: PASS", green.stdout)
            only_green = run_tdd(
                [
                    "record",
                    "--phase",
                    "green",
                    "--test",
                    "only_green",
                    "--log",
                    str(log_path),
                    "--",
                    sys.executable,
                    "-c",
                    "import sys; sys.exit(0)",
                ]
            )
            self.assertEqual(only_green.returncode, 0, only_green.stderr)
            lines = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 3)
            red_row = json.loads(lines[0])
            self.assertEqual(red_row["phase"], "red")
            self.assertEqual(red_row["test"], "string_to_int")
            self.assertEqual(red_row["exit_code"], 3)
            self.assertIs(red_row["pass"], False)
            self.assertIsInstance(red_row["timestamp"], str)
            self.assertTrue(red_row["timestamp"])
            self.assertIsInstance(red_row["commit"], str)
            self.assertTrue(red_row["commit"])
            status = run_tdd(["status", "--log", str(log_path)])
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIn("string_to_int: red-before-green", status.stdout)
            self.assertIn("only_green: missing-red", status.stdout)


if __name__ == "__main__":
    unittest.main()
